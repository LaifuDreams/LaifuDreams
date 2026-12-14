# LaifuDreams

Private source repository for the LaifuDreams Flask site hosted on the production M1.

## Baseline status

The initial source snapshot was exported from the M1 on December 13, 2026. It contains the main application file, shared templates, storefront CSS and JavaScript, and maintenance scripts. The initial export policy omitted several runtime modules, including the English Journal and Spanish storefront packages. This snapshot is incomplete and has no deployment trigger.

Production databases, credentials, customer files, uploads, logs, backups, and media stay outside Git. Before setting up merge-to-deploy, complete and test the source inventory against the M1. Keep runtime data and media in place when deploying code.
