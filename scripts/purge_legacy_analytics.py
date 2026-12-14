"""Run only while the web service is stopped and a verified backup exists.
Preserves empty legacy tables for compatibility with existing migration history.
"""
import sqlite3
TABLES={'analytics_events','analytics_daily','analytics_product_daily','analytics_referrer_daily','analytics_campaign_daily','analytics_automation_daily','analytics_artwork_daily'}
def purge(db):
    con=sqlite3.connect(db,timeout=15)
    try:
        con.execute('PRAGMA secure_delete=ON')
        con.execute('BEGIN IMMEDIATE')
        present={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        removed={}
        for name in sorted(TABLES & present):
            removed[name]=con.execute('SELECT COUNT(*) FROM "'+name+'"').fetchone()[0]
            con.execute('DELETE FROM "'+name+'"')
        if 'settings' in present:con.execute("DELETE FROM settings WHERE key='analytics_last_maintenance_day'")
        con.commit()
        if con.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Database integrity failed after analytics retirement')
        return removed
    except BaseException:con.rollback();raise
    finally:con.close()
