-- =============================================================================
-- 00_load_raw.sql
-- Purpose: Load untouched raw CSVs from data/ into DuckDB raw_* tables.
-- Note: We force created_at and promo_code to VARCHAR so DuckDB does NOT
--       silently parse UTC 'Z' strings into local timestamps.
-- =============================================================================

CREATE OR REPLACE TABLE raw_orders AS
SELECT *
FROM read_csv(
    'data/orders.csv',
    header = true,
    types = {
        'order_id': 'VARCHAR',
        'customer_id': 'VARCHAR',
        'store_id': 'VARCHAR',
        'rider_id': 'VARCHAR',
        'city': 'VARCHAR',
        'created_at': 'VARCHAR',
        'source_system': 'VARCHAR',
        'status': 'VARCHAR',
        'gmv': 'DOUBLE',
        'discount': 'DOUBLE',
        'delivery_fee': 'DOUBLE',
        'promo_code': 'VARCHAR',
        'promised_minutes': 'INTEGER',
        'delivered_minutes': 'INTEGER',
        'is_test': 'BOOLEAN'
    }
);

CREATE OR REPLACE TABLE raw_customers AS
SELECT * FROM read_csv_auto('data/customers.csv', header = true);

CREATE OR REPLACE TABLE raw_experiment AS
SELECT * FROM read_csv_auto('data/experiment_assignment.csv', header = true);

CREATE OR REPLACE TABLE raw_stores AS
SELECT * FROM read_csv_auto('data/stores.csv', header = true);

CREATE OR REPLACE TABLE raw_riders AS
SELECT * FROM read_csv_auto('data/riders.csv', header = true);

CREATE OR REPLACE TABLE raw_rider_cost AS
SELECT * FROM read_csv_auto('data/cost_rider_by_hour.csv', header = true);
