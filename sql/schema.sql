DROP TABLE IF EXISTS fact_sales;
DROP TABLE IF EXISTS dim_customer;
DROP TABLE IF EXISTS dim_product;
DROP TABLE IF EXISTS dim_date;

-- dimensi pelanggan
CREATE TABLE dim_customer (
    customer_sk      INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id      VARCHAR(50)    NOT NULL UNIQUE,
    is_unidentified  BOOLEAN        NOT NULL DEFAULT FALSE,
    recency_days     INT            CHECK (recency_days >= 0),
    frequency        INT            CHECK (frequency >= 1),
    monetary         DECIMAL(15, 2) CHECK (monetary > 0),
    cluster          INT            CHECK (cluster >= 0),
    segment_name     VARCHAR(100)   NOT NULL
);

-- dimensi produk
CREATE TABLE dim_product (
    product_sk       INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    variation_id     VARCHAR(50)    NOT NULL UNIQUE,
    product_id       VARCHAR(50)    NOT NULL,
    product_name     VARCHAR(255)   NOT NULL,
    variation_name   VARCHAR(255),
    sku_ref          VARCHAR(100),
    abc_class        CHAR(1)        NOT NULL CHECK (abc_class IN ('A', 'B', 'C'))
);
CREATE INDEX idx_dim_product_product_id ON dim_product (product_id);

-- dimensi waktu
CREATE TABLE dim_date (
    date_sk          INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transaction_date DATE           NOT NULL UNIQUE
);

-- tabel fakta penjualan 
CREATE TABLE fact_sales (
    sales_sk         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_sk      INT            NOT NULL REFERENCES dim_customer (customer_sk),
    product_sk       INT            NOT NULL REFERENCES dim_product (product_sk),
    date_sk          INT            NOT NULL REFERENCES dim_date (date_sk),
    order_no         VARCHAR(50)    NOT NULL,
    quantity         INT            NOT NULL CHECK (quantity > 0),
    unit_price       DECIMAL(15, 2) NOT NULL CHECK (unit_price >= 0),
    item_revenue     DECIMAL(15, 2) NOT NULL CHECK (item_revenue >= 0)
);
CREATE INDEX idx_fact_sales_customer_sk ON fact_sales (customer_sk);
CREATE INDEX idx_fact_sales_product_sk ON fact_sales (product_sk);
CREATE INDEX idx_fact_sales_date_sk ON fact_sales (date_sk);
