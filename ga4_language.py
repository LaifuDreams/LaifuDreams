"""Optional aggregate reports for the existing Growth snapshot."""
from decimal import Decimal, InvalidOperation


REPORT_ERRORS = (ValueError, OSError, TypeError, KeyError, IndexError, InvalidOperation)
DURATION = "userEngagementDuration"
EVENTS = (
    "view_item", "begin_checkout", "purchase", "preview_studio_open",
    "free_wallpaper_download_click", "newsletter_submit", "select_item",
)


def field_filter(name, value):
    return {"filter": {"fieldName": name, "stringFilter": {
        "matchType": "EXACT", "value": value, "caseSensitive": True,
    }}}


def single_decimal(response, metric):
    """Use the same completeness checks as counts, then parse a bounded decimal."""
    headers = [header.get("name") for header in response.get("metricHeaders", [])]
    rows = response.get("rows", [])
    meta = response.get("metadata", {})
    if (headers != [metric] or response.get("dimensionHeaders")
            or response.get("rowCount", len(rows)) != 1 or len(rows) != 1
            or any(meta.get(key) for key in (
                "subjectToThresholding", "dataLossFromOtherRow", "samplingMetadatas", "schemaRestrictionResponse"
            ))):
        return None
    values = rows[0]["metricValues"]
    if len(values) != 1:
        return None
    value = Decimal(values[0]["value"])
    return value if value.is_finite() and 0 <= value <= Decimal("1e15") else None


def collect_languages(call, common, report_values):
    output = {}
    for language in ("en", "es"):
        language_filter = field_filter("customEvent:content_language", language)
        args = dict(common, dimensionFilter=language_filter)
        metrics = ("activeUsers", "sessions", "engagedSessions", "screenPageViews")
        counts = None
        try:
            rows = report_values(call(dict(args, metrics=[{"name": name} for name in metrics])), metrics)
            if rows is not None and len(rows) == 1:
                counts = dict(zip(metrics, rows[0][1]))
        except REPORT_ERRORS:
            pass
        result = dict(counts=counts, events=None, landing=None, source=None, country=None,
                      engagement_rate=None, average_engagement_seconds=None,
                      revenue_in_property_currency=None, purchase_session_rate=None)
        output[language] = result

        if counts is None:
            continue
        sessions = counts["sessions"]
        if sessions:
            result["engagement_rate"] = round(100 * counts["engagedSessions"] / sessions, 1)
            try:
                duration = single_decimal(call(dict(args, metrics=[{"name": DURATION}])), DURATION)
                if duration is not None:
                    result["average_engagement_seconds"] = float(round(duration / sessions, 1))
            except REPORT_ERRORS:
                pass

        event_filter = {"filter": {"fieldName": "eventName", "inListFilter": {
            "values": list(EVENTS), "caseSensitive": True,
        }}}
        try:
            rows = report_values(call(dict(args, dimensions=[{"name": "eventName"}],
                metrics=[{"name": "eventCount"}], dimensionFilter={"andGroup": {
                    "expressions": [language_filter, event_filter]}})), ("eventCount",), ("eventName",))
            if rows is not None:
                counts_by_event = {dim[0]: num[0] for dim, num in rows}
                if len(counts_by_event) == len(rows) and counts_by_event.keys() <= set(EVENTS):
                    result["events"] = {**dict.fromkeys(EVENTS, 0), **counts_by_event}
                    if "purchase" not in counts_by_event:
                        result["events"]["purchase"] = None
        except REPORT_ERRORS:
            pass

        if result["events"] and result["events"]["purchase"]:
            metric = "purchaseRevenue"
            try:
                response = call(dict(args, metrics=[{"name": metric}]))
                value = single_decimal(response, metric)
                currency = response.get("metadata", {}).get("currencyCode", "")
                if value is not None and len(currency) == 3 and currency.isascii() and currency.isupper() and currency.isalpha():
                    result["revenue_in_property_currency"] = {"value": format(value, ".2f"), "currency": currency}
            except REPORT_ERRORS:
                pass

            metric = "sessionKeyEventRate:purchase"
            try:
                value = single_decimal(call(dict(args, metrics=[{"name": metric}])), metric)
                if value is not None and value <= 1:
                    result["purchase_session_rate"] = float(round(100 * value, 2))
            except REPORT_ERRORS:
                pass

        for key, dimension in (("landing", "landingPage"), ("source", "sessionSourceMedium"), ("country", "country")):
            try:
                response = call(dict(args, dimensions=[{"name": dimension}], metrics=[{"name": "sessions"}],
                                     limit=8, orderBys=[{"metric": {"metricName": "sessions"}, "desc": True}]))
                if type(response.get("rowCount")) is int and response["rowCount"] > 8:
                    response = dict(response, rowCount=len(response.get("rows", ())))
                rows = report_values(response, ("sessions",), (dimension,))
                if rows is not None:
                    result[key] = [[row[0][0][:160], row[1][0]] for row in rows]
            except REPORT_ERRORS:
                pass
    return output
