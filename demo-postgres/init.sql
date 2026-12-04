CREATE TABLE inventory (
    item_id integer PRIMARY KEY,
    item_name text NOT NULL,
    quantity integer NOT NULL CHECK (quantity >= 0)
);

INSERT INTO inventory (item_id, item_name, quantity) VALUES
    (1, 'iron-plate', 100),
    (2, 'copper-plate', 80);

CREATE TABLE job_queue (
    job_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    payload text NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'done'))
);

INSERT INTO job_queue (payload) VALUES
    ('smelt iron'),
    ('smelt copper'),
    ('craft gears');
