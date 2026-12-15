# Offline CSV Reconciler

Open `index.html` in a desktop browser, choose a reference CSV and an actual CSV, and select the column that identifies a record. A second key is optional. Choose an amount column to compare exact decimal values within a tolerance. Use **Load sample data** for a built-in fictional example including an amount discrepancy, missing records, and a duplicate key.

The free edition checks one pair at a time. It accepts UTF-8, comma-separated files up to 2 MiB each and handles quoted fields, including embedded line breaks. It processes files locally. Its standalone HTML works without a network connection.

Regenerate the public HTML and the shared parser block in the R&D calculator with `python scripts/build_csv_reconcile.py`. Then run the usual site build to update the hub. The optional Pro kit is built outside the website checkout.
