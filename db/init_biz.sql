CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS biz;

CREATE TABLE biz.categories (
    category_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL UNIQUE,
    parent_id UUID REFERENCES biz.categories(category_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE biz.products (
    product_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    category_id UUID NOT NULL REFERENCES biz.categories(category_id),
    price NUMERIC(10,2) NOT NULL CHECK (price >= 0),
    stock INTEGER NOT NULL DEFAULT 0 CHECK (stock >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE biz.campaigns (
    campaign_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    type VARCHAR(50),
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE biz.users (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username VARCHAR(100) NOT NULL UNIQUE,
    email VARCHAR(200) NOT NULL UNIQUE,
    gender VARCHAR(10),
    age_group VARCHAR(20),
    province VARCHAR(50),
    city VARCHAR(50),
    city_tier SMALLINT,
    channel VARCHAR(50),
    registered_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE biz.orders (
    order_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES biz.users(user_id),
    order_status VARCHAR(50) NOT NULL DEFAULT 'pending',
    total_amount NUMERIC(12,2) NOT NULL CHECK (total_amount >= 0),
    paid_amount NUMERIC(12,2) CHECK (paid_amount >= 0),
    discount_amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
    payment_method VARCHAR(50),
    province VARCHAR(50),
    city VARCHAR(50),
    city_tier SMALLINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    paid_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE biz.order_items (
    item_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id UUID NOT NULL REFERENCES biz.orders(order_id),
    product_id UUID NOT NULL REFERENCES biz.products(product_id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(10,2) NOT NULL CHECK (unit_price >= 0)
);

CREATE TABLE biz.refunds (
    refund_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id UUID NOT NULL REFERENCES biz.orders(order_id),
    amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
    reason TEXT,
    refund_status VARCHAR(50) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

CREATE TABLE biz.order_campaigns (
    order_id UUID NOT NULL REFERENCES biz.orders(order_id),
    campaign_id UUID NOT NULL REFERENCES biz.campaigns(campaign_id),
    PRIMARY KEY (order_id, campaign_id)
);

CREATE INDEX idx_orders_created_at ON biz.orders(created_at);
CREATE INDEX idx_orders_paid_at ON biz.orders(paid_at);
CREATE INDEX idx_orders_user_id ON biz.orders(user_id);
CREATE INDEX idx_orders_status ON biz.orders(order_status);
CREATE INDEX idx_orders_province ON biz.orders(province);
CREATE INDEX idx_orders_city_tier ON biz.orders(city_tier);
CREATE INDEX idx_order_items_order_id ON biz.order_items(order_id);
CREATE INDEX idx_order_items_product_id ON biz.order_items(product_id);
CREATE INDEX idx_refunds_order_id ON biz.refunds(order_id);
CREATE INDEX idx_refunds_created_at ON biz.refunds(created_at);
CREATE INDEX idx_refunds_status ON biz.refunds(refund_status);
CREATE INDEX idx_users_channel ON biz.users(channel);
CREATE INDEX idx_users_city_tier ON biz.users(city_tier);
