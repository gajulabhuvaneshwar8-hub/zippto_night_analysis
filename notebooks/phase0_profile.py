"""
Phase 0: Raw Data Profiling (read-only).
Loads every file in data/ without changing anything, prints schemas, nulls,
distinct values, ranges, and checks every assumption in the brief.
"""

from pathlib import Path
import json
import pandas as pd

DATA_DIR = Path("data")

CITY_MAP = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
}


def norm_city(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().str.lower().map(CITY_MAP)


def parse_created_at_ist(df: pd.DataFrame) -> pd.Series:
    """Parse app timestamps as naive IST and legacy_pos Z timestamps as UTC -> IST."""
    s = df["created_at"].astype("string")
    is_z = s.str.endswith("Z")
    # Parse UTC strings ending in Z
    utc_ts = pd.to_datetime(s.where(is_z), utc=True, errors="coerce")
    utc_as_ist = utc_ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    # Parse non-Z strings as naive IST
    ist_ts = pd.to_datetime(s.where(~is_z), errors="coerce")
    return ist_ts.where(~is_z, utc_as_ist)


def section(title: str) -> None:
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)


def profile_table(name: str, df: pd.DataFrame) -> None:
    section(f"TABLE: {name} | shape={df.shape}")
    print("dtypes:")
    print(df.dtypes.to_string())
    print("\nnull counts:")
    print(df.isna().sum().to_string())
    print("\nnunique:")
    print(df.nunique(dropna=False).to_string())
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col]):
            print(f"  {col}: min={df[col].min()}, p50={df[col].median()}, p99={df[col].quantile(0.99)}, max={df[col].max()}")
        elif df[col].nunique(dropna=False) <= 20:
            vc = df[col].value_counts(dropna=False)
            formatted = {repr(k): int(v) for k, v in vc.items()}
            print(f"  {col} values: {formatted}")
        elif col in ("created_at", "signup_date", "assigned_at"):
            print(f"  {col}: min={df[col].dropna().min()} | max={df[col].dropna().max()}")


def main() -> None:
    # Keep raw strings for created_at so we see exact formatting
    orders = pd.read_csv(DATA_DIR / "orders.csv", dtype={"created_at": "string", "promo_code": "string"})
    customers = pd.read_csv(DATA_DIR / "customers.csv")
    exp = pd.read_csv(DATA_DIR / "experiment_assignment.csv")
    stores = pd.read_csv(DATA_DIR / "stores.csv")
    riders = pd.read_csv(DATA_DIR / "riders.csv")
    rider_cost = pd.read_csv(DATA_DIR / "cost_rider_by_hour.csv")
    cost_sheet = json.loads((DATA_DIR / "cost_sheet.json").read_text())

    # 1. Basic table profiles
    profile_table("orders.csv", orders)
    profile_table("customers.csv", customers)
    profile_table("experiment_assignment.csv", exp)
    profile_table("stores.csv", stores)
    profile_table("riders.csv", riders)
    profile_table("cost_rider_by_hour.csv", rider_cost)
    section("FILE: cost_sheet.json")
    print(json.dumps(cost_sheet, indent=2))

    # 2. Timestamp format & source_system verification
    section("CHECK: source_system & timestamp formats")
    orders["ends_with_z"] = orders["created_at"].str.endswith("Z").fillna(False)
    print(pd.crosstab(orders["source_system"], orders["ends_with_z"], dropna=False, margins=True))
    print("\nSample app created_at:", orders.loc[orders["source_system"] == "app", "created_at"].head(5).tolist())
    print("Sample legacy_pos created_at:", orders.loc[orders["source_system"] == "legacy_pos", "created_at"].head(5).tolist())

    # Check if any timestamp fails to parse
    orders["parsed_ist"] = parse_created_at_ist(orders)
    orders["raw_hour"] = pd.to_datetime(
        orders["created_at"].str.replace("T", " ").str.replace("Z", ""), errors="coerce"
    ).dt.hour
    orders["ist_hour"] = orders["parsed_ist"].dt.hour
    print("\nUnparseable created_at rows:", int(orders["parsed_ist"].isna().sum()))
    print("parsed_ist min:", orders["parsed_ist"].min(), "| max:", orders["parsed_ist"].max())

    # Hour-of-day pattern comparing app vs legacy_pos (raw hour vs converted IST hour)
    print("\nHour-of-day % by source_system (RAW hour vs CONVERTED IST hour):")
    non_test = orders[(orders["is_test"] == False) & (~orders["order_id"].str.endswith("-R"))]
    raw_pct = pd.crosstab(non_test["raw_hour"], non_test["source_system"], normalize="columns") * 100
    ist_pct = pd.crosstab(non_test["ist_hour"], non_test["source_system"], normalize="columns") * 100
    comp = pd.DataFrame({
        "app_raw_%": raw_pct["app"].round(2),
        "legacy_raw_%": raw_pct["legacy_pos"].round(2),
        "app_ist_%": ist_pct["app"].round(2),
        "legacy_ist_%": ist_pct["legacy_pos"].round(2),
    })
    print(comp.to_string())
    print("Correlation of hourly shares (raw):", round(raw_pct["app"].corr(raw_pct["legacy_pos"]), 4))
    print("Correlation of hourly shares (IST):", round(ist_pct["app"].corr(ist_pct["legacy_pos"]), 4))

    # 3. Duplicates deep-dive
    section("CHECK: Duplicates")
    full_dup_extra = int(orders.duplicated(subset=[c for c in orders.columns if c not in ("ends_with_z", "parsed_ist", "raw_hour", "ist_hour")], keep="first").sum())
    full_dup_all_rows = int(orders.duplicated(subset=[c for c in orders.columns if c not in ("ends_with_z", "parsed_ist", "raw_hour", "ist_hour")], keep=False).sum())
    raw_cols = [c for c in orders.columns if c not in ("ends_with_z", "parsed_ist", "raw_hour", "ist_hour")]
    oid_dup_all_rows = int(orders.duplicated(subset=["order_id"], keep=False).sum())
    oid_dup_extra = int(orders.duplicated(subset=["order_id"], keep="first").sum())
    oid_dup_ids = int(orders.loc[orders.duplicated(subset=["order_id"], keep=False), "order_id"].nunique())

    print(f"Exact full-row duplicate rows (keep='first', i.e. removable): {full_dup_extra}")
    print(f"Exact full-row duplicate rows (keep=False, all rows involved): {full_dup_all_rows}")
    print(f"Rows sharing an order_id (keep=False): {oid_dup_all_rows}")
    print(f"Extra rows sharing an order_id (keep='first'): {oid_dup_extra}")
    print(f"Distinct order_ids with >1 row: {oid_dup_ids}")

    dups = orders[orders.duplicated(subset=["order_id"], keep=False)].copy()
    print("\nAny duplicate order_ids that are refund (-R) rows?", int(dups["order_id"].str.endswith("-R").sum()))
    print("Any duplicate order_ids that are test (is_test=True) rows?", int(dups["is_test"].sum()))
    print("Duplicate status breakdown:\n", dups["status"].value_counts(dropna=False).to_string())

    # Multiplicity of duplicated order_ids
    grp_sizes = dups.groupby("order_id").size().value_counts().sort_index()
    print("\nRow count per duplicated order_id:\n", grp_sizes.to_string())

    # Compare fields within each duplicated order_id group
    compare_cols = [c for c in raw_cols if c != "order_id"]
    diff_counts = {}
    for col in compare_cols:
        # Use string representation so NaN==NaN isn't flagged as difference
        n_diff = (dups.groupby("order_id")[col].nunique(dropna=False) > 1).sum()
        if n_diff > 0:
            diff_counts[col] = int(n_diff)
    print("\nFields that differ within duplicate order_id groups (# of order_ids):", diff_counts)

    # Specifically check parsed_ist difference within duplicate order_id groups
    ts_span = dups.groupby("order_id")["parsed_ist"].agg(lambda s: (s.max() - s.min()).total_seconds())
    print("\nTime difference (seconds) between duplicate copies AFTER UTC->IST conversion:")
    print(ts_span.value_counts().sort_index().head(20).to_string())

    # Raw string difference vs parsed_ist difference
    raw_ts_diff = (dups.groupby("order_id")["created_at"].nunique() > 1)
    ist_ts_same = (ts_span == 0)
    print("\nDuplicate order_ids where raw created_at differs:", int(raw_ts_diff.sum()))
    print("Duplicate order_ids where raw created_at differs BUT parsed_ist is identical (0s):", int((raw_ts_diff & ist_ts_same).sum()))
    print("Duplicate order_ids where parsed_ist differs (>0s):", int((~ist_ts_same).sum()))

    # Source system combination for duplicate order_ids
    src_combo = dups.groupby("order_id")["source_system"].apply(lambda s: "+".join(sorted(s.tolist())))
    print("\nSource system combinations in duplicate order_ids:\n", src_combo.value_counts().to_string())

    # Sample 3 cross-system duplicate pairs
    cross_ids = src_combo[src_combo == "app+legacy_pos"].index[:3].tolist()
    if cross_ids:
        print("\nSample app+legacy_pos duplicate pairs:")
        print(dups[dups["order_id"].isin(cross_ids)][["order_id", "source_system", "created_at", "parsed_ist", "city", "status", "gmv", "delivered_minutes"]].sort_values(["order_id", "source_system"]).to_string(index=False))

    # Sample 3 same-timestamp non-identical pairs if city/other differs
    if diff_counts:
        for col in ["city", "delivered_minutes", "gmv", "status", "discount", "delivery_fee", "promo_code"]:
            if col in diff_counts:
                bad_ids = dups.groupby("order_id")[col].nunique(dropna=False)
                sample_ids = bad_ids[bad_ids > 1].index[:2].tolist()
                print(f"\nSample duplicate order_ids differing on {col}:")
                print(dups[dups["order_id"].isin(sample_ids)][["order_id", "source_system", "created_at", "parsed_ist", "city", "status", "gmv", "discount", "delivery_fee", "promo_code", "delivered_minutes"]].sort_values("order_id").to_string(index=False))

    # 4. Refunds deep-dive
    section("CHECK: Refunds & Status")
    is_ref_id = orders["order_id"].str.endswith("-R")
    is_ref_status = orders["status"] == "REFUNDED"
    print(f"Rows ending in '-R': {int(is_ref_id.sum())}")
    print(f"Rows with status=='REFUNDED': {int(is_ref_status.sum())}")
    print(f"Overlap (both -R and REFUNDED): {int((is_ref_id & is_ref_status).sum())}")
    print(f"Rows with gmv < 0: {int((orders['gmv'] < 0).sum())}")
    print(f"Cross-tab status vs gmv<0:\n{pd.crosstab(orders['status'], orders['gmv'] < 0, margins=True)}")

    ref_rows = orders[is_ref_status].copy()
    ref_rows["base_order_id"] = ref_rows["order_id"].str[:-2]
    non_ref_orders = orders[~is_ref_status].copy()
    base_lookup = non_ref_orders.drop_duplicates(subset=["order_id"], keep="first").set_index("order_id")

    print("\nRefund rows non-null/distinct checks:")
    print("  delivery_fee values:", ref_rows["delivery_fee"].value_counts(dropna=False).to_dict())
    print("  discount values min/max:", ref_rows["discount"].min(), ref_rows["discount"].max())
    print("  delivered_minutes non-null:", int(ref_rows["delivered_minutes"].notna().sum()))
    print("  is_test True:", int(ref_rows["is_test"].sum()))
    print("  source_system:", ref_rows["source_system"].value_counts(dropna=False).to_dict())
    print("  unique base_order_ids:", ref_rows["base_order_id"].nunique(), "vs refund rows:", len(ref_rows))

    has_base = ref_rows["base_order_id"].isin(base_lookup.index)
    print(f"Refund rows WITH matching base order_id: {int(has_base.sum())}")
    print(f"Refund rows WITHOUT matching base order_id (orphans): {int((~has_base).sum())}")
    if (~has_base).sum() > 0:
        print("Sample orphan refund rows:")
        print(ref_rows[~has_base][["order_id", "customer_id", "store_id", "city", "created_at", "gmv", "status", "source_system"]].head(20).to_string(index=False))
        # Check if orphan refund customers exist in customers.csv or base orders
        orph = ref_rows[~has_base]
        print("Orphan refund customers in customers.csv:", int(orph["customer_id"].isin(customers["customer_id"]).sum()))
        print("Orphan refund sum(gmv):", round(float(orph["gmv"].sum()), 2))

    # Status of matched base orders
    matched_ref = ref_rows[has_base].copy()
    matched_ref["base_status"] = matched_ref["base_order_id"].map(base_lookup["status"])
    matched_ref["base_gmv"] = matched_ref["base_order_id"].map(base_lookup["gmv"])
    matched_ref["abs_ref_vs_base_ratio"] = matched_ref["gmv"].abs() / matched_ref["base_gmv"]
    print("\nMatched base order status:\n", matched_ref["base_status"].value_counts(dropna=False).to_string())
    print("Matched |refund_gmv| / base_gmv: min=", round(float(matched_ref["abs_ref_vs_base_ratio"].min()), 4),
          "p50=", round(float(matched_ref["abs_ref_vs_base_ratio"].median()), 4),
          "max=", round(float(matched_ref["abs_ref_vs_base_ratio"].max()), 4))
    print("Refunds where |refund_gmv| == base_gmv (full refund):", int((matched_ref["gmv"].abs().round(2) == matched_ref["base_gmv"].round(2)).sum()))
    print("Refunds where |refund_gmv| < base_gmv (partial refund):", int((matched_ref["gmv"].abs().round(2) < matched_ref["base_gmv"].round(2)).sum()))
    print("Refunds where |refund_gmv| > base_gmv:", int((matched_ref["gmv"].abs().round(2) > matched_ref["base_gmv"].round(2)).sum()))

    # Cancelled check
    canc = orders[orders["status"] == "CANCELLED"]
    print(f"\nCANCELLED rows: {len(canc)}, delivered_minutes non-null: {int(canc['delivered_minutes'].notna().sum())}, is_test True: {int(canc['is_test'].sum())}")
    deliv = orders[orders["status"] == "DELIVERED"]
    print(f"DELIVERED rows: {len(deliv)}, delivered_minutes null: {int(deliv['delivered_minutes'].isna().sum())}")

    # 5. Test orders check
    section("CHECK: Test orders")
    is_t_id = orders["order_id"].str.startswith("T")
    is_t_cust = orders["customer_id"] == "C_TEST_QA"
    print("is_test True:", int(orders["is_test"].sum()))
    print("order_id starts with 'T':", int(is_t_id.sum()))
    print("customer_id == 'C_TEST_QA':", int(is_t_cust.sum()))
    print("is_test vs startsWith('T') crosstab:\n", pd.crosstab(orders["is_test"], is_t_id, margins=True))
    test_rows = orders[orders["is_test"] == True]
    print("test rows status:", test_rows["status"].value_counts(dropna=False).to_dict())
    print("test rows gmv values:", test_rows["gmv"].value_counts(dropna=False).to_dict())
    print("test rows customer_id values:", test_rows["customer_id"].value_counts(dropna=False).to_dict())
    print("test rows in customers.csv:", int(test_rows["customer_id"].isin(customers["customer_id"]).sum()))

    # 6. Referential integrity & missing IDs
    section("CHECK: Referential integrity")
    non_test_all = orders[orders["is_test"] == False].copy()
    miss_cust = non_test_all[~non_test_all["customer_id"].isin(customers["customer_id"])]
    print(f"Non-test order rows with customer_id missing from customers.csv: {len(miss_cust)}")
    if len(miss_cust) > 0:
        print("  Distinct missing customer_ids:", miss_cust["customer_id"].nunique())
        print("  Sample:", miss_cust["customer_id"].value_counts().head(10).to_dict())

    miss_store = non_test_all[~non_test_all["store_id"].isin(stores["store_id"])]
    print(f"Non-test order rows with store_id missing from stores.csv: {len(miss_store)}")
    miss_rider = non_test_all[~non_test_all["rider_id"].isin(riders["rider_id"])]
    print(f"Non-test order rows with rider_id missing from riders.csv: {len(miss_rider)}")

    cust_miss_exp = customers[~customers["customer_id"].isin(exp["customer_id"])]
    exp_miss_cust = exp[~exp["customer_id"].isin(customers["customer_id"])]
    print(f"Customers missing from experiment_assignment.csv: {len(cust_miss_exp)}")
    print(f"experiment_assignment rows missing from customers.csv: {len(exp_miss_cust)}")
    print("Duplicate customer_id in customers.csv:", int(customers["customer_id"].duplicated().sum()))
    print("Duplicate customer_id in experiment_assignment.csv:", int(exp["customer_id"].duplicated().sum()))
    print("Duplicate store_id in stores.csv:", int(stores["store_id"].duplicated().sum()))
    print("Duplicate rider_id in riders.csv:", int(riders["rider_id"].duplicated().sum()))

    # 7. City spellings & mismatches
    section("CHECK: City spellings & order/store/customer/rider mismatches")
    print("Raw distinct cities in orders.csv (repr -> count):")
    for k, v in orders["city"].value_counts(dropna=False).items():
        print(f"  {repr(k)}: {v}")
    orders["city_norm"] = norm_city(orders["city"])
    print("Unmapped city values in orders.csv:", int(orders["city_norm"].isna().sum()))

    print("\nDistinct cities in customers.csv:", customers["city"].value_counts(dropna=False).to_dict())
    print("Distinct cities in stores.csv:", stores["city"].value_counts(dropna=False).to_dict())
    print("Distinct cities in riders.csv:", riders["city"].value_counts(dropna=False).to_dict())

    chk = orders[orders["is_test"] == False].copy()
    chk["store_city"] = chk["store_id"].map(stores.set_index("store_id")["city"])
    chk["cust_city"] = chk["customer_id"].map(customers.set_index("customer_id")["city"])
    chk["rider_city"] = chk["rider_id"].map(riders.set_index("rider_id")["city"])
    print("\nNon-test mismatches:")
    print("  order city != store city:", int((chk["city_norm"] != chk["store_city"]).sum()))
    print("  order city != customer city:", int((chk["city_norm"] != chk["cust_city"]).sum()))
    print("  store city != customer city:", int((chk["store_city"] != chk["cust_city"]).sum()))
    print("  order city != rider city:", int((chk["city_norm"] != chk["rider_city"]).sum()))
    mm_os = chk[chk["city_norm"] != chk["store_city"]]
    if len(mm_os) > 0:
        print("  Sample order vs store mismatch:\n", mm_os[["order_id", "city", "city_norm", "store_id", "store_city", "cust_city"]].head(10).to_string(index=False))
    mm_oc = chk[chk["city_norm"] != chk["cust_city"]]
    if len(mm_oc) > 0:
        print("  Sample order vs customer mismatch:\n", mm_oc[["order_id", "city", "city_norm", "store_id", "store_city", "cust_city"]].head(10).to_string(index=False))

    # 8. Outliers (GMV, discount, delivery_fee, delivered_minutes)
    section("CHECK: Outliers & valid ranges (non-test, non-refund)")
    base = orders[(orders["is_test"] == False) & (orders["status"] != "REFUNDED")].copy()
    for col in ["gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes"]:
        s = base[col].dropna()
        print(f"{col}: n={len(s)}, min={s.min()}, p1={s.quantile(0.01):.2f}, p5={s.quantile(0.05):.2f}, "
              f"p50={s.median():.2f}, p95={s.quantile(0.95):.2f}, p99={s.quantile(0.99):.2f}, "
              f"p99.9={s.quantile(0.999):.2f}, max={s.max()}")

    print("\ngmv <= 0:", int((base["gmv"] <= 0).sum()))
    print("gmv > 5000:", int((base["gmv"] > 5000).sum()))
    print("gmv > 10000:", int((base["gmv"] > 10000).sum()))
    print("discount < 0:", int((base["discount"] < 0).sum()))
    print("discount > gmv:", int((base["discount"] > base["gmv"]).sum()))
    print("discount == 0:", int((base["discount"] == 0).sum()), "| discount > 0:", int((base["discount"] > 0).sum()))
    print("delivery_fee distinct:", base["delivery_fee"].value_counts(dropna=False).sort_index().to_dict())
    print("delivered_minutes <= 0:", int((base["delivered_minutes"] <= 0).sum()))
    print("delivered_minutes > 60:", int((base["delivered_minutes"] > 60).sum()))
    print("delivered_minutes > 120:", int((base["delivered_minutes"] > 120).sum()))
    print("Top 10 gmv rows:")
    print(base.nlargest(10, "gmv")[["order_id", "city_norm", "status", "gmv", "discount", "delivery_fee", "promo_code", "delivered_minutes"]].to_string(index=False))
    print("\nTop 10 delivered_minutes rows:")
    print(base.nlargest(10, "delivered_minutes")[["order_id", "city_norm", "status", "gmv", "promised_minutes", "delivered_minutes", "parsed_ist"]].to_string(index=False))
    print("\nBottom 10 delivered_minutes rows:")
    print(base.nsmallest(10, "delivered_minutes")[["order_id", "city_norm", "status", "gmv", "promised_minutes", "delivered_minutes", "parsed_ist"]].to_string(index=False))

    # 9. Launch boundary, NIGHT15, delivery_fee, experiment group behavior
    section("CHECK: Pre-launch vs Post-launch (2026-09-28 00:00 IST), NIGHT15, & free_delivery")
    launch = pd.Timestamp("2026-09-28 00:00:00")
    base_dedup = base.drop_duplicates(subset=["order_id"], keep="first").copy()
    base_dedup["post_launch"] = base_dedup["parsed_ist"] >= launch
    base_dedup["is_night"] = base_dedup["ist_hour"].isin([0, 1, 2, 3])
    base_dedup["exp_group"] = base_dedup["customer_id"].map(exp.set_index("customer_id")["experiment_group"])
    base_dedup["night_enabled_store"] = base_dedup["store_id"].map(stores.set_index("store_id")["night_enabled"])

    print("Orders (deduped non-test non-refund) by post_launch x is_night:")
    print(pd.crosstab(base_dedup["post_launch"], base_dedup["is_night"], margins=True))

    print("\nOrders (DELIVERED only, deduped non-test) by post_launch x is_night:")
    dd = base_dedup[base_dedup["status"] == "DELIVERED"]
    print(pd.crosstab(dd["post_launch"], dd["is_night"], margins=True))

    print("\nAny night orders on non-night-enabled stores?")
    print(pd.crosstab(base_dedup["is_night"], base_dedup["night_enabled_store"], dropna=False, margins=True))

    print("\npromo_code by post_launch x is_night:")
    print(pd.crosstab([base_dedup["post_launch"], base_dedup["is_night"]], base_dedup["promo_code"].fillna("NULL"), margins=True))

    print("\ndelivery_fee by post_launch x is_night:")
    print(pd.crosstab([base_dedup["post_launch"], base_dedup["is_night"]], base_dedup["delivery_fee"], margins=True))

    print("\nPost-launch NIGHT delivery_fee by experiment_group:")
    pl_night = base_dedup[(base_dedup["post_launch"]) & (base_dedup["is_night"])]
    print(pd.crosstab(pl_night["experiment_group" if "experiment_group" in pl_night else "exp_group"], pl_night["delivery_fee"], dropna=False, margins=True))

    print("\nPost-launch DAY delivery_fee by experiment_group:")
    pl_day = base_dedup[(base_dedup["post_launch"]) & (~base_dedup["is_night"])]
    print(pd.crosstab(pl_day["exp_group"], pl_day["delivery_fee"], dropna=False, margins=True))

    print("\nPre-launch delivery_fee by experiment_group:")
    pre = base_dedup[~base_dedup["post_launch"]]
    print(pd.crosstab(pre["exp_group"], pre["delivery_fee"], dropna=False, margins=True))

    print("\nPost-launch NIGHT delivered_minutes vs promised_minutes (exact equality count):")
    dd_post = dd[dd["post_launch"]]
    print("  Post-launch NIGHT: <= promised:", int((dd_post.loc[dd_post["is_night"], "delivered_minutes"] <= dd_post.loc[dd_post["is_night"], "promised_minutes"]).sum()),
          "| == promised:", int((dd_post.loc[dd_post["is_night"], "delivered_minutes"] == dd_post.loc[dd_post["is_night"], "promised_minutes"]).sum()),
          "| total:", int(dd_post["is_night"].sum()))
    print("  Post-launch DAY: <= promised:", int((dd_post.loc[~dd_post["is_night"], "delivered_minutes"] <= dd_post.loc[~dd_post["is_night"], "promised_minutes"]).sum()),
          "| == promised:", int((dd_post.loc[~dd_post["is_night"], "delivered_minutes"] == dd_post.loc[~dd_post["is_night"], "promised_minutes"]).sum()),
          "| total:", int((~dd_post["is_night"]).sum()))

    print("\nWeek span (days from 2026-08-03 00:00 IST):")
    start = pd.Timestamp("2026-08-03 00:00:00")
    dd["week_num"] = ((dd["parsed_ist"] - start).dt.days // 7) + 1
    print(dd.groupby("week_num").agg(
        min_dt=("parsed_ist", "min"),
        max_dt=("parsed_ist", "max"),
        orders=("order_id", "count"),
        night_orders=("is_night", "sum"),
    ).to_string())


if __name__ == "__main__":
    main()
