#!/usr/bin/env python3
import os, pandas as pd

SRC = os.path.expanduser("/home/robebeaiwiz/Downloads/Untitled spreadsheet - Sheet1.csv")
DST = os.path.expanduser("/home/robebeaiwiz/signal-sunday-readings-bot/reading_schedule.cleaned.csv")

def only_digits(s: str) -> str:
    s = "" if s is None else str(s)
    d = "".join(ch for ch in s if ch.isdigit())
    if not d:
        return ""
    if len(d) == 10:  # add US country code if needed
        d = "1" + d
    return d

def main():
    # Skip the title row
    df = pd.read_csv(SRC, dtype=str, skiprows=1)
    # Keep first 7 columns (in case of trailing commas)
    df = df.iloc[:, :7]
    # Strip column whitespace
    df.columns = [c.strip() for c in df.columns]
    # Canonical headers expected by the bot
    df.columns = ["Date","Pauline","Pauline_Phone","Catholic","Catholic_Phone","Acts","Acts_Phone"]

    # Clean names
    for col in ["Pauline","Catholic","Acts"]:
        df[col] = (df[col].fillna("").astype(str).str.strip()
                   .replace({"NA":"","N/A":"","na":"","Na":"","n/a":""}))

    # Clean phones
    for col in ["Pauline_Phone","Catholic_Phone","Acts_Phone"]:
        df[col] = (df[col].fillna("").astype(str).str.strip()
                   .replace({"NA":"","N/A":"","na":"","Na":"","n/a":""})
                   .map(only_digits))

    # Clean date strings
    df["Date"] = df["Date"].fillna("").astype(str).str.strip()

    # Drop completely empty rows
    mask_empty = (df[["Pauline","Catholic","Acts","Pauline_Phone","Catholic_Phone","Acts_Phone"]] == "").all(axis=1)
    df = df[~mask_empty].copy()

    # Save in correct order
    df = df[["Date","Pauline","Pauline_Phone","Catholic","Catholic_Phone","Acts","Acts_Phone"]]
    df.to_csv(DST, index=False)
    print(f"Cleaned CSV written to: {DST}")

if __name__ == "__main__":
    main()

