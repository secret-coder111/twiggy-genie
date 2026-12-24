CREATE TABLE IF NOT EXISTS restaurants (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL, cuisine TEXT NOT NULL,
    lat DOUBLE PRECISION NOT NULL, lng DOUBLE PRECISION NOT NULL, rating REAL NOT NULL,
    is_open INTEGER NOT NULL, open_hours TEXT NOT NULL, price_band INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS by_city ON restaurants(city, is_open);
CREATE TABLE IF NOT EXISTS dishes (
    id TEXT PRIMARY KEY, restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
    name TEXT NOT NULL, veg_type TEXT NOT NULL, jain_friendly INTEGER NOT NULL,
    spice_level INTEGER NOT NULL, allergens TEXT NOT NULL, price INTEGER NOT NULL CHECK(price>0),
    prep_minutes INTEGER NOT NULL, rating REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS on_menu ON dishes(restaurant_id);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, email TEXT UNIQUE, password_hash TEXT, profile TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_choices (
    session_digest TEXT PRIMARY KEY REFERENCES sessions(digest) ON DELETE CASCADE,
    list_id TEXT NOT NULL, revision INTEGER NOT NULL, expires BIGINT NOT NULL,
    dish_ids TEXT NOT NULL, quantity INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cart_items (
    user_id TEXT NOT NULL REFERENCES users(id), dish_id TEXT NOT NULL REFERENCES dishes(id),
    quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 50), PRIMARY KEY(user_id, dish_id)
);
CREATE TABLE IF NOT EXISTS cart_rules (
    user_id TEXT PRIMARY KEY REFERENCES users(id), rules TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS previews (
    digest TEXT PRIMARY KEY, user_id TEXT NOT NULL UNIQUE REFERENCES users(id),
    revision INTEGER NOT NULL, snapshot TEXT NOT NULL, expires BIGINT NOT NULL,
    challenge TEXT
);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), snapshot TEXT NOT NULL,
    placed BIGINT NOT NULL, cancelled BIGINT, preview_digest TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS order_history ON orders(user_id, placed);
