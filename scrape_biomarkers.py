#!/usr/bin/env python3
"""
Function Health Biomarker Scraper
Logs in, calls the results-report API, and exports all biomarker results to CSV.
"""

import csv
import json
import os
import sys
import argparse
import requests
from playwright.sync_api import sync_playwright

BASE_API = "https://member-app-mid.functionhealth.com"
OUTPUT_CSV = "biomarkers.csv"
CSV_HEADERS = [
    "Biomarker Name",
    "Date of Service",
    "Test Result",
    "Units",
    "Optimal Range Low",
    "Optimal Range High",
    "Out of Lab Range",
]


def get_auth_token(email: str, password: str) -> str:
    """Login via Playwright and capture the Bearer token."""
    token = None

    def handle_response(response):
        nonlocal token
        if token:
            return
        req_auth = response.request.headers.get("authorization", "")
        if req_auth.startswith("Bearer ") and BASE_API in response.url:
            token = req_auth

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("response", handle_response)

        print("[1/3] Logging in…")
        page.goto("https://my.functionhealth.com/login", wait_until="networkidle")
        page.wait_for_selector('input[placeholder="Email"]', timeout=15000)
        page.fill('input[placeholder="Email"]', email)
        page.click('button:has-text("Continue")')
        page.wait_for_selector('input[type="password"]', timeout=15000)
        page.fill('input[type="password"]', password)
        page.click('button:has-text("Log in")')
        page.wait_for_url(lambda url: "login" not in url, timeout=30000)
        page.wait_for_timeout(3000)

        if not token:
            raise RuntimeError("Could not capture auth token after login.")

        print(f"  Auth token captured.")
        browser.close()

    return token


def fetch_results_report(auth_header: str) -> list[dict]:
    """Fetch all biomarker results from the results-report API."""
    print("[2/3] Fetching results from API…")
    headers = {
        "authorization": auth_header,
        "accept": "application/json",
        "user-agent": "Mozilla/5.0",
    }
    resp = requests.get(f"{BASE_API}/api/v1/results-report", headers=headers, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    records = data.get("data", {}).get("biomarkerResultsRecord", [])
    print(f"  Got {len(records)} biomarker records.")
    return records


def build_rows(records: list[dict]) -> list[dict]:
    """Convert API records into CSV rows (one row per result date per biomarker)."""
    rows = []

    for rec in records:
        name = rec.get("biomarker", {}).get("name", "")

        # Units: top-level field, or fall through to individual results
        units_default = rec.get("units", "")

        # Range bounds: use rangeMin/rangeMax which map to the
        # "Below Range" / "Above Range" thresholds shown on the site.
        INFINITY_SENTINELS = {"-Infinity", "Infinity", "-inf", "inf", ""}

        def clean(val):
            return "" if val in INFINITY_SENTINELS else val

        opt_low = clean(rec.get("rangeMin", ""))
        opt_high = clean(rec.get("rangeMax", ""))

        # Each entry in biomarkerResults is one draw/result date
        for result in rec.get("biomarkerResults", []):
            if not result.get("visible", True):
                continue

            units = result.get("measurementUnits") or units_default
            out_of_lab = "Yes" if result.get("testResultOutOfRange") else "No"

            rows.append({
                "Biomarker Name": name,
                "Date of Service": result.get("dateOfService", ""),
                "Test Result": result.get("testResult", ""),
                "Units": units.strip(),
                "Optimal Range Low": opt_low,
                "Optimal Range High": opt_high,
                "Out of Lab Range": out_of_lab,
            })

    # Sort by biomarker name, then date
    rows.sort(key=lambda r: (r["Biomarker Name"], r["Date of Service"]))
    return rows


def export_csv(rows: list[dict], output_path: str):
    print(f"[3/3] Writing {len(rows)} rows to {output_path}…")
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADERS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"  Done! → {output_path}")


def main():
    parser = argparse.ArgumentParser(description="Export Function Health biomarkers to CSV")
    parser.add_argument("--output", default=OUTPUT_CSV, help=f"Output CSV (default: {OUTPUT_CSV})")
    args = parser.parse_args()

    email = os.environ.get("FH_EMAIL") or input("Function Health email: ").strip()
    password = os.environ.get("FH_PASSWORD") or input("Function Health password: ").strip()

    auth_header = get_auth_token(email, password)
    records = fetch_results_report(auth_header)
    rows = build_rows(records)

    if not rows:
        print("No data found.")
        sys.exit(1)

    export_csv(rows, args.output)
    print(f"\nSummary: {len(rows)} result rows across {len(records)} biomarkers stored in {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
