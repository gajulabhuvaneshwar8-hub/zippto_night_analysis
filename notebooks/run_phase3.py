"""
Phase 3 Runner (Unit Economics, M2):
1. Runs sql/05_unit_economics.sql (Q8 sensitivity, hour-band waterfall, city waterfall,
   experiment group night margin, break-even & store-night distribution, city x group,
   one real night order worked by hand).
2. Computes sensitivity tables (AOV, orders/store-night, delivery fee, store cost) and
   exact break-even combinations in Python from the SQL-queried baseline.
3. Updates docs/answers_table.{csv,md} with Q8 sensitivity and Q7 note.
4. Saves Phase 3 tables to docs/ for committing.
"""

from pathlib import Path
import duckdb
import pandas as pd

DB_PATH = Path("zippto.duckdb")
DOCS_DIR = Path("docs")


def show(title: str, df: pd.DataFrame) -> None:
    print("\n" + "=" * 88)
    print(title)
    print("=" * 88)
    print(df.to_string(index=False))


def main() -> None:
    DOCS_DIR.mkdir(exist_ok=True)
    con = duckdb.connect(str(DB_PATH))

    sql_text = Path("sql/05_unit_economics.sql").read_text(encoding="utf-8")
    stmts = [s.strip() for s in sql_text.split(";") if s.strip() and not all(l.strip().startswith("--") for l in s.strip().splitlines())]

    labels = [
        "q8_sensitivity",
        "waterfall_hour_band",
        "waterfall_city",
        "waterfall_night_exp_group",
        "breakeven_by_city",
        "night_city_x_group",
        "sample_night_order",
    ]
    dfs = {}
    for label, stmt in zip(labels, stmts):
        dfs[label] = con.execute(stmt).df()
        show(label.upper(), dfs[label])

    # Baseline numbers for sensitivity (queried directly from order_economics)
    base = con.execute("""
        SELECT
            AVG(gmv) AS aov,
            AVG(discount) AS avg_discount,
            AVG(discount) / AVG(gmv) AS discount_rate,
            AVG(delivery_fee) AS avg_fee,
            AVG(rider_cost) AS avg_rider,
            AVG(packaging_cost) AS avg_pack,
            COUNT(*) AS night_orders,
            (SELECT COUNT(*) FROM store_night_calendar) AS store_nights,
            (SELECT AVG(night_orders) FROM store_night_calendar) AS avg_orders_per_sn
        FROM order_economics
        WHERE since_launch = true AND is_night = true;
    """).df().iloc[0]

    aov0 = float(base["aov"])
    disc_rate = float(base["discount_rate"])  # keep discount proportional to GMV
    fee0 = float(base["avg_fee"])
    rider0 = float(base["avg_rider"])
    pack0 = float(base["avg_pack"])
    ops0 = float(base["avg_orders_per_sn"])
    sc0 = 2300.0

    def night_cm(aov=aov0, ops=ops0, fee=fee0, store_cost=sc0, keep_disc_rate=True):
        disc = aov * disc_rate if keep_disc_rate else float(base["avg_discount"])
        net_rev = 0.22 * (aov - disc) + fee
        return net_rev - rider0 - pack0 - (store_cost / ops)

    # 1D sensitivity table (holding other levers at baseline)
    sens_rows = []
    for label, val, cm in [
        ("BASELINE (current night avg)", f"AOV ₹{aov0:.2f}, {ops0:.2f} ord/sn, fee ₹{fee0:.2f}, sc ₹{sc0:.0f}", night_cm()),
        ("AOV +10% (disc scales)", f"₹{aov0*1.10:.2f}", night_cm(aov=aov0*1.10)),
        ("AOV +20% (disc scales)", f"₹{aov0*1.20:.2f}", night_cm(aov=aov0*1.20)),
        ("AOV +₹100 (matches day AOV ₹575)", f"₹{aov0+100:.2f}", night_cm(aov=aov0+100)),
        ("AOV +₹110", f"₹{aov0+110:.2f}", night_cm(aov=aov0+110)),
        ("Volume +20% ord/store-night", f"{ops0*1.20:.2f}", night_cm(ops=ops0*1.20)),
        ("Volume +50% ord/store-night", f"{ops0*1.50:.2f}", night_cm(ops=ops0*1.50)),
        ("Volume 47.2 ord/store-night", "47.23", night_cm(ops=47.23)),
        ("Delivery fee = ₹0 (100% free)", "₹0.00", night_cm(fee=0.0)),
        ("Delivery fee = ₹15 (day parity)", "₹15.00", night_cm(fee=15.0)),
        ("Delivery fee = ₹25 (drop waiver)", "₹25.00", night_cm(fee=25.0)),
        ("Delivery fee = ₹35", "₹35.00", night_cm(fee=35.0)),
        ("Store cost = ₹1,800 (-22%)", "₹1,800", night_cm(store_cost=1800.0)),
        ("Store cost = ₹1,500 (-35%)", "₹1,500", night_cm(store_cost=1500.0)),
        ("Store cost = ₹1,150 (-50%, e.g. close 2 hrs)", "₹1,150", night_cm(store_cost=1150.0)),
    ]:
        sens_rows.append({"lever": label, "value": val, "cm_per_order": round(cm, 2), "margin_positive": cm >= 0})
    sens_1d = pd.DataFrame(sens_rows)
    show("SENSITIVITY (1D): SINGLE-LEVER IMPACT ON NIGHT MARGIN/ORDER (OPTION A)", sens_1d)

    # 2D sensitivity grid: Delivery Fee (₹0, ₹15, ₹25, ₹35) x Orders/store-night (25, 33, 40, 48, 55)
    grid_rows = []
    for fee in [0.0, 15.0, 25.0, 35.0]:
        row = {"delivery_fee": f"₹{int(fee)}"}
        for ops in [25, 32.75, 40, 48, 55]:
            row[f"{ops}_ord_sn"] = round(night_cm(ops=ops, fee=fee), 2)
        grid_rows.append(row)
    sens_2d_fee_ops = pd.DataFrame(grid_rows)
    show("SENSITIVITY (2D): DELIVERY FEE x ORDERS/STORE-NIGHT (at current AOV ₹475.08, store cost ₹2,300)", sens_2d_fee_ops)

    # 2D sensitivity grid: City-level fee = ₹25 (no waiver) & AOV = ₹575 (day parity / MOV)
    city_fix_df = dfs["waterfall_city"].query("period == 'Night'").copy()
    city_sn = con.execute("""
        SELECT city, AVG(night_orders) AS avg_ops, COUNT(*) AS sn
        FROM store_night_calendar GROUP BY city
    """).df()
    city_fix = city_fix_df.merge(city_sn, on="city")
    city_fix["cm_if_fee_25"] = (city_fix["goods_margin_22pct"] + 25.0 - city_fix["avg_rider_cost"] - city_fix["avg_packaging"] - city_fix["avg_store_cost"]).round(2)
    city_fix["cm_if_fee_25_and_aov_575"] = (0.22 * (575.0 * (1 - disc_rate)) + 25.0 - city_fix["avg_rider_cost"] - city_fix["avg_packaging"] - city_fix["avg_store_cost"]).round(2)
    city_fix["cm_if_fee_25_and_sc_1500"] = (city_fix["goods_margin_22pct"] + 25.0 - city_fix["avg_rider_cost"] - city_fix["avg_packaging"] - (1500.0 / city_fix["avg_ops"])).round(2)
    city_fix["cm_if_2stores_closed_2x_vol"] = (city_fix["goods_margin_22pct"] + 25.0 - city_fix["avg_rider_cost"] - city_fix["avg_packaging"] - (2300.0 / (city_fix["avg_ops"] * 2.0))).round(2)
    city_fix_out = city_fix[["city", "avg_ops", "cm_after_store", "cm_if_fee_25", "cm_if_fee_25_and_aov_575", "cm_if_fee_25_and_sc_1500", "cm_if_2stores_closed_2x_vol"]]
    show("WHICH CITIES ARE FIXABLE? (Simulated cm/order under concrete levers)", city_fix_out)

    # Extra check: Store-level orders per store-night & clearing break-even
    be_overall = float(dfs["breakeven_by_city"].loc[dfs["breakeven_by_city"]["city"] == "ALL CITIES", "breakeven_orders_per_store_night"].iloc[0])
    store_summary = con.execute(f"""
        SELECT
            s.city,
            s.store_id,
            ROUND(AVG(s.night_orders), 1) AS avg_orders_sn,
            SUM(CASE WHEN s.night_orders >= {be_overall} THEN 1 ELSE 0 END) AS nights_clear_be,
            ROUND(100.0 * SUM(CASE WHEN s.night_orders >= {be_overall} THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_clear_be,
            ROUND(AVG(o.cm_opt_a), 2) AS avg_cm_opt_a
        FROM store_night_calendar s
        JOIN order_economics o
            ON s.store_id = o.store_id AND s.night_date = o.order_date AND o.is_night = true AND o.since_launch = true
        GROUP BY s.city, s.store_id
        ORDER BY avg_cm_opt_a DESC;
    """).df()
    # Wait: above join multiplies store_night_calendar rows by orders! Fix with two CTEs so avg_orders_sn & pct_clear_be are exact.
    store_summary = con.execute(f"""
        WITH sn AS (
            SELECT
                city, store_id,
                ROUND(AVG(night_orders), 1) AS avg_orders_sn,
                SUM(CASE WHEN night_orders >= {be_overall} THEN 1 ELSE 0 END) AS nights_clear_be,
                ROUND(100.0 * SUM(CASE WHEN night_orders >= {be_overall} THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct_clear_be
            FROM store_night_calendar
            GROUP BY city, store_id
        ),
        ord AS (
            SELECT
                store_id,
                COUNT(*) AS total_night_orders,
                ROUND(AVG(cm_opt_a), 2) AS avg_cm_opt_a,
                ROUND(SUM(cm_opt_a), 2) AS total_cm_inr
            FROM order_economics
            WHERE since_launch = true AND is_night = true
            GROUP BY store_id
        )
        SELECT sn.city, sn.store_id, ord.total_night_orders, sn.avg_orders_sn, sn.nights_clear_be, sn.pct_clear_be, ord.avg_cm_opt_a, ord.total_cm_inr
        FROM sn JOIN ord ON sn.store_id = ord.store_id
        ORDER BY ord.avg_cm_opt_a DESC;
    """).df()
    show("STORE-LEVEL NIGHT PROFITABILITY (16 night-enabled stores)", store_summary)

    # Save Phase 3 CSVs to docs/
    dfs["waterfall_hour_band"].to_csv(DOCS_DIR / "m2_waterfall_hour_band.csv", index=False)
    dfs["waterfall_city"].to_csv(DOCS_DIR / "m2_waterfall_city.csv", index=False)
    dfs["waterfall_night_exp_group"].to_csv(DOCS_DIR / "m2_waterfall_night_exp_group.csv", index=False)
    dfs["breakeven_by_city"].to_csv(DOCS_DIR / "m2_breakeven_by_city.csv", index=False)
    dfs["night_city_x_group"].to_csv(DOCS_DIR / "m2_night_city_x_group.csv", index=False)
    sens_1d.to_csv(DOCS_DIR / "m2_sensitivity_1d.csv", index=False)
    sens_2d_fee_ops.to_csv(DOCS_DIR / "m2_sensitivity_2d_fee_ops.csv", index=False)
    city_fix_out.to_csv(DOCS_DIR / "m2_city_fixability.csv", index=False)
    store_summary.to_csv(DOCS_DIR / "m2_store_summary.csv", index=False)

    # Also update docs/answers_table.{csv,md} with Q8 sensitivity & Q7 note
    ans_df = pd.read_csv(DOCS_DIR / "answers_table.csv")
    q8s = dfs["q8_sensitivity"].iloc[0]
    q7_note_df = con.execute("""
        SELECT city, ROUND(AVG(cm_opt_a), 2) AS cm
        FROM order_economics WHERE since_launch AND is_night GROUP BY city ORDER BY cm ASC
    """).df()
    hyd_cm = float(q7_note_df.loc[q7_note_df["city"] == "Hyderabad", "cm"].iloc[0])
    gur_cm = float(q7_note_df.loc[q7_note_df["city"] == "Gurugram", "cm"].iloc[0])
    gap_hg = abs(hyd_cm - gur_cm)

    ans_df.loc[ans_df["question_id"] == "Q7", "assumptions"] = (
        f"Each city has 4 night-enabled stores x 56 nights = 224 store-nights (₹515,200). "
        f"Note: Hyderabad (₹{hyd_cm:.2f}) vs Gurugram (₹{gur_cm:.2f}) differs by only ₹{gap_hg:.2f}/order; "
        f"the main driver is store cost per order (Hyderabad ₹101.80 vs Bengaluru ₹51.16). Verified by V_Q7."
    )
    ans_df.loc[ans_df["question_id"] == "Q8", "answer"] = (
        f"{q8s['pct_repeat_2plus_night']:.2f}% ({int(q8s['repeat_2plus_night']):,} / {int(q8s['night_customers']):,}) "
        f"[Sensitivity — 2+ orders of ANY kind since launch: {q8s['pct_repeat_2plus_any']:.2f}% "
        f"({int(q8s['repeat_2plus_any']):,} / {int(q8s['night_customers']):,})]"
    )
    ans_df.to_csv(DOCS_DIR / "answers_table.csv", index=False)

    ans_md = [
        "# Zippto Night Owl — 12 Questions Answer Table (M3)\n",
        "All answers derived from `clean_orders` in `zippto.duckdb` (except Q10 audit table & Q11 raw table). "
        "Q1, Q6, Q7, Q11, and Q12 cross-checked via independent SQL queries in `sql/verify_independent.sql`.\n",
        "| ID | Question | Answer | File | Assumptions |",
        "|---|---|---|---|---|",
    ]
    for _, r in ans_df.iterrows():
        ans_md.append(f"| {r['question_id']} | {r['question']} | {r['answer']} | `{r['file']}` | {r['assumptions']} |")
    (DOCS_DIR / "answers_table.md").write_text("\n".join(ans_md) + "\n", encoding="utf-8")

    # Write one clean summary markdown docs/m2_unit_economics.md
    s = dfs["sample_night_order"].iloc[0]
    wf_night = dfs["waterfall_city"][dfs["waterfall_city"]["period"] == "Night"]
    night_cm_all = float(wf_night["total_cm_inr"].sum() / wf_night["orders"].sum())
    night_total_cm = float(wf_night["total_cm_inr"].sum())
    pct_clear_all = float(
        dfs["breakeven_by_city"].loc[dfs["breakeven_by_city"]["city"] == "ALL CITIES", "pct_store_nights_clearing_be"].iloc[0]
    )
    md = [
        "# M2 — Unit Economics Summary (Option A Primary)\n",
        "Generated from `zippto.duckdb` via `sql/05_unit_economics.sql` and `notebooks/run_phase3.py`.\n",
        "## Key Headline Numbers\n",
        f"- **Night CM/order (all cities):** ₹{night_cm_all:.2f} "
        f"(total night loss: **₹{night_total_cm:,.2f}** across 56 nights)",
        f"- **Overall break-even orders/store-night:** **{be_overall:.2f}** (vs avg `32.75`, median `31.0`)",
        f"- **Share of store-nights clearing break-even:** **{pct_clear_all:.2f}%**",
        "\n## Real Night Order Worked by Hand\n",
        f"- `order_id`: `{s['order_id']}` | `store_id`: `{s['store_id']}` ({s['city']}) | `ordered_at_ist`: `{s['ordered_at_ist']}` | `experiment_group`: `{s['experiment_group']}` | `promo_code`: `{s['promo_code']}`",
        f"- Goods margin: `0.22 × (₹{s['gmv']:.2f} − ₹{s['discount']:.2f}) = ₹{0.22*(s['gmv']-s['discount']):.4f}`",
        f"- Net revenue: `₹{0.22*(s['gmv']-s['discount']):.4f} + ₹{s['delivery_fee']:.2f} = ₹{s['net_rev_opt_a']:.4f}`",
        f"- Less rider (`₹{s['rider_cost']:.2f}`) & packaging (`₹{s['packaging_cost']:.2f}`) → CM before store cost: **`₹{s['cm_before_store']:.4f}`**",
        f"- Less store cost (`₹2,300 ÷ {int(s['orders_in_this_store_night'])} orders` on that store-night = `₹{s['allocated_store_cost']:.4f}`) → **Final CM: `₹{s['cm_opt_a']:.4f}`**",
    ]
    (DOCS_DIR / "m2_unit_economics.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    con.close()
    print("\nSaved Phase 3 CSVs & m2_unit_economics.md and updated docs/answers_table.{csv,md}")


if __name__ == "__main__":
    main()
