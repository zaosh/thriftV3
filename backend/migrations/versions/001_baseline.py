"""001_baseline — full clean schema (Q5 squash)

Single migration creating the entire corrected schema from scratch.
Includes organic_items view and initial system_settings seed data.
Clean enums: ReturnStatus has only completed/rejected (Q7).
New BillEventType variant: sale_voided (required by Phase 3).

Revision ID: 001_baseline
Revises: (none — this is the history root)
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── ENUM types (created before tables that reference them) ────────────────
    op.execute("""
        CREATE TYPE user_role AS ENUM ('staff', 'admin', 'superadmin')
    """)
    op.execute("""
        CREATE TYPE item_category AS ENUM (
            'tshirt', 'pants', 'jacket', 'dress', 'skirt',
            'shorts', 'sweater', 'hoodie', 'other'
        )
    """)
    op.execute("""
        CREATE TYPE item_type AS ENUM (
            'plain', 'graphic', 'patterned', 'striped', 'band',
            'anime', 'sports', 'vintage_graphic', 'holiday',
            'branded', 'statement', 'unknown'
        )
    """)
    op.execute("""
        CREATE TYPE item_condition AS ENUM ('excellent', 'good', 'fair', 'worn')
    """)
    op.execute("""
        CREATE TYPE item_status AS ENUM (
            'in_stock', 'sold', 'reserved', 'archived', 'exchanged'
        )
    """)
    op.execute("""
        CREATE TYPE payment_type AS ENUM ('cash', 'card', 'other')
    """)
    op.execute("""
        CREATE TYPE refund_method_enum AS ENUM ('cash', 'card', 'store_credit')
    """)
    op.execute("""
        CREATE TYPE return_status_enum AS ENUM ('completed', 'rejected')
    """)
    op.execute("""
        CREATE TYPE returned_item_condition_enum AS ENUM (
            'excellent', 'good', 'fair', 'worn', 'damaged'
        )
    """)
    op.execute("""
        CREATE TYPE exchange_status_enum AS ENUM ('pending', 'completed', 'cancelled')
    """)
    op.execute("""
        CREATE TYPE bill_event_type_enum AS ENUM (
            'purchase', 'sale_voided',
            'exchange_initiated', 'exchange_completed',
            'return_initiated', 'return_completed',
            'item_added'
        )
    """)
    op.execute("""
        CREATE TYPE job_type_enum AS ENUM (
            'cv_phase_a', 'cv_phase_b', 'fashion_attributes',
            'print_label', 'print_retry'
        )
    """)
    op.execute("""
        CREATE TYPE job_status_enum AS ENUM (
            'pending', 'processing', 'complete', 'failed', 'cancelled'
        )
    """)

    # ── users ─────────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE users (
            id              SERIAL PRIMARY KEY,
            username        VARCHAR(50)  NOT NULL UNIQUE,
            password_hash   VARCHAR(255) NOT NULL,
            role            user_role    NOT NULL DEFAULT 'staff',
            is_active       BOOLEAN      NOT NULL DEFAULT TRUE,
            must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
            created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX idx_users_username ON users(username)")

    # ── customers ─────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE customers (
            id              BIGSERIAL    PRIMARY KEY,
            customer_uid    VARCHAR(20)  NOT NULL UNIQUE,
            first_name      VARCHAR(80),
            last_name       VARCHAR(80),
            phone           VARCHAR(20),
            email           VARCHAR(255),
            notes           TEXT,
            is_active       BOOLEAN      NOT NULL DEFAULT TRUE,
            deleted_at      TIMESTAMPTZ,
            gdpr_erased_at  TIMESTAMPTZ,
            tenant_id       INTEGER      NOT NULL DEFAULT 1,
            created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX idx_customers_last_name    ON customers(last_name)")
    op.execute("CREATE INDEX idx_customers_created_at  ON customers(created_at)")
    op.execute("CREATE INDEX idx_customers_tenant_id   ON customers(tenant_id)")

    # ── items ─────────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE items (
            id                      SERIAL       PRIMARY KEY,
            barcode                 VARCHAR(20)  NOT NULL UNIQUE,
            category                item_category NOT NULL,
            color                   VARCHAR(30),
            secondary_color         VARCHAR(30),
            type                    item_type    NOT NULL,
            label                   VARCHAR(100),
            size                    VARCHAR(10),
            condition               item_condition NOT NULL,
            price                   NUMERIC(10,2) NOT NULL,
            cv_confidence           FLOAT,
            cv_raw_output           JSONB,
            cv_color_correct        BOOLEAN,
            cv_type_correct         BOOLEAN,
            cv_phase_b_complete     BOOLEAN      NOT NULL DEFAULT FALSE,
            fashion_attributes      JSONB,
            image_path              VARCHAR(500),
            image_thumb_path        VARCHAR(500),
            status                  item_status  NOT NULL DEFAULT 'in_stock',
            notes                   TEXT,
            bulk_group_id           UUID,
            bulk_sequence           INTEGER,
            created_by              INTEGER      REFERENCES users(id),
            sold_at                 TIMESTAMPTZ,
            deleted_at              TIMESTAMPTZ,
            exchange_eligible       BOOLEAN      NOT NULL DEFAULT FALSE,
            exchange_fee_paid       NUMERIC(10,2),
            is_exchange_item        BOOLEAN      NOT NULL DEFAULT FALSE,
            exchange_marker_detected BOOLEAN,
            original_item_id        INTEGER      REFERENCES items(id),
            exchanged_at            TIMESTAMPTZ,
            created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX idx_items_status         ON items(status)")
    op.execute("CREATE INDEX idx_items_category_color ON items(category, color)")
    op.execute("CREATE INDEX idx_items_label          ON items(label)")
    op.execute("CREATE INDEX idx_items_created_at     ON items(created_at)")
    op.execute("CREATE INDEX idx_items_sold_at        ON items(sold_at)")
    op.execute("CREATE INDEX idx_items_bulk_group     ON items(bulk_group_id)")

    # ── sales ─────────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE sales (
            id                  SERIAL       PRIMARY KEY,
            sale_ref            VARCHAR(30)  NOT NULL UNIQUE,
            receipt_number      VARCHAR(30)  NOT NULL UNIQUE,
            customer_id         BIGINT       REFERENCES customers(id),
            subtotal            NUMERIC(10,2) NOT NULL,
            discount_amount     NUMERIC(10,2) NOT NULL DEFAULT 0,
            tax_rate            NUMERIC(5,4)  NOT NULL DEFAULT 0,
            tax_amount          NUMERIC(10,2) NOT NULL DEFAULT 0,
            total_amount        NUMERIC(10,2) NOT NULL,
            exchange_fee_total  NUMERIC(10,2) NOT NULL DEFAULT 0,
            payment_type        payment_type NOT NULL,
            cashier_id          INTEGER      REFERENCES users(id),
            notes               TEXT,
            voided_at           TIMESTAMPTZ,
            voided_by           INTEGER      REFERENCES users(id),
            created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX idx_sales_created_at  ON sales(created_at)")
    op.execute("CREATE INDEX idx_sales_customer_id ON sales(customer_id)")

    # ── sale_items ────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE sale_items (
            id       SERIAL      PRIMARY KEY,
            sale_id  INTEGER     NOT NULL REFERENCES sales(id)  ON DELETE RESTRICT,
            item_id  INTEGER     NOT NULL REFERENCES items(id)  ON DELETE RESTRICT,
            price    NUMERIC(10,2) NOT NULL
        )
    """)
    op.execute("CREATE INDEX idx_sale_items_sale_id ON sale_items(sale_id)")
    op.execute("CREATE INDEX idx_sale_items_item_id ON sale_items(item_id)")

    # ── returns ───────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE returns (
            id                  BIGSERIAL    PRIMARY KEY,
            return_ref          VARCHAR(30)  NOT NULL UNIQUE,
            original_sale_id    INTEGER      NOT NULL REFERENCES sales(id) ON DELETE RESTRICT,
            customer_id         BIGINT       REFERENCES customers(id),
            return_reason       TEXT         NOT NULL,
            processed_by        INTEGER      NOT NULL REFERENCES users(id),
            refund_amount       NUMERIC(10,2) NOT NULL,
            refund_method       refund_method_enum NOT NULL,
            status              return_status_enum NOT NULL DEFAULT 'completed',
            notes               TEXT,
            completed_at        TIMESTAMPTZ,
            tenant_id           INTEGER      NOT NULL DEFAULT 1,
            created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX idx_returns_original_sale_id ON returns(original_sale_id)")
    op.execute("CREATE INDEX idx_returns_customer_id      ON returns(customer_id)")
    op.execute("CREATE INDEX idx_returns_tenant_id        ON returns(tenant_id)")

    # ── return_items ──────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE return_items (
            id              SERIAL      PRIMARY KEY,
            return_id       BIGINT      NOT NULL REFERENCES returns(id) ON DELETE CASCADE,
            item_id         INTEGER     NOT NULL REFERENCES items(id)   ON DELETE RESTRICT,
            original_price  NUMERIC(10,2) NOT NULL,
            refund_price    NUMERIC(10,2) NOT NULL,
            tenant_id       INTEGER     NOT NULL DEFAULT 1,
            CONSTRAINT uq_return_items_item_id UNIQUE (item_id)
        )
    """)
    op.execute("CREATE INDEX idx_return_items_return_id  ON return_items(return_id)")
    op.execute("CREATE INDEX idx_return_items_tenant_id  ON return_items(tenant_id)")

    # ── exchanges ─────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE exchanges (
            id                              BIGSERIAL    PRIMARY KEY,
            exchange_ref                    VARCHAR(30)  NOT NULL UNIQUE,
            original_sale_id                INTEGER      NOT NULL REFERENCES sales(id),
            original_item_id                INTEGER      NOT NULL REFERENCES items(id) UNIQUE,
            new_item_id                     INTEGER      REFERENCES items(id) UNIQUE,
            customer_id                     BIGINT       NOT NULL REFERENCES customers(id),
            exchange_reason                 TEXT         NOT NULL,
            returned_item_condition         returned_item_condition_enum NOT NULL,
            returned_item_image_confirmed   BOOLEAN      NOT NULL DEFAULT FALSE,
            exchange_fee                    NUMERIC(10,2) NOT NULL,
            status                          exchange_status_enum NOT NULL DEFAULT 'pending',
            processed_by                    INTEGER      NOT NULL REFERENCES users(id),
            notes                           TEXT,
            created_at                      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            updated_at                      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            completed_at                    TIMESTAMPTZ,
            tenant_id                       INTEGER      NOT NULL DEFAULT 1,
            CONSTRAINT chk_exchanges_image_confirmed CHECK (returned_item_image_confirmed = TRUE)
        )
    """)
    op.execute("CREATE INDEX idx_exchanges_sale       ON exchanges(original_sale_id)")
    op.execute("CREATE INDEX idx_exchanges_customer   ON exchanges(customer_id)")
    op.execute("CREATE INDEX idx_exchanges_status     ON exchanges(status)")
    op.execute("CREATE INDEX idx_exchanges_tenant_id  ON exchanges(tenant_id)")

    # ── bill_history ──────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE bill_history (
            id          BIGSERIAL           PRIMARY KEY,
            sale_id     INTEGER             NOT NULL REFERENCES sales(id),
            event_type  bill_event_type_enum NOT NULL,
            item_id     INTEGER             REFERENCES items(id),
            exchange_id BIGINT              REFERENCES exchanges(id),
            return_id   BIGINT              REFERENCES returns(id),
            description TEXT                NOT NULL,
            created_by  INTEGER             NOT NULL REFERENCES users(id),
            created_at  TIMESTAMPTZ         NOT NULL DEFAULT NOW(),
            tenant_id   INTEGER             NOT NULL DEFAULT 1
        )
    """)
    op.execute("CREATE INDEX idx_bill_history_sale       ON bill_history(sale_id)")
    op.execute("CREATE INDEX idx_bill_history_created_at ON bill_history(created_at)")
    op.execute("CREATE INDEX idx_bill_history_tenant_id  ON bill_history(tenant_id)")

    # ── job_queue ─────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE job_queue (
            id              BIGSERIAL       PRIMARY KEY,
            job_type        job_type_enum   NOT NULL,
            status          job_status_enum NOT NULL DEFAULT 'pending',
            priority        INTEGER         NOT NULL DEFAULT 5,
            item_id         INTEGER         REFERENCES items(id),
            payload         JSONB           NOT NULL DEFAULT '{}',
            result          JSONB,
            error_message   TEXT,
            attempts        INTEGER         NOT NULL DEFAULT 0,
            max_attempts    INTEGER         NOT NULL DEFAULT 3,
            next_retry_at   TIMESTAMPTZ,
            created_at      TIMESTAMPTZ     NOT NULL,
            started_at      TIMESTAMPTZ,
            completed_at    TIMESTAMPTZ,
            created_by      INTEGER         REFERENCES users(id)
        )
    """)
    op.execute("CREATE INDEX ix_job_queue_poll        ON job_queue(status, priority, created_at)")
    op.execute("CREATE INDEX ix_job_queue_item_id     ON job_queue(item_id)")
    op.execute("CREATE INDEX ix_job_queue_type_status ON job_queue(job_type, status)")

    # ── system_settings ───────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE system_settings (
            key         VARCHAR(64) PRIMARY KEY,
            value       TEXT        NOT NULL,
            description TEXT,
            updated_by  INTEGER     REFERENCES users(id),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            tenant_id   INTEGER     NOT NULL DEFAULT 1
        )
    """)
    op.execute("CREATE INDEX idx_system_settings_tenant_id ON system_settings(tenant_id)")

    # ── audit_log ─────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE audit_log (
            id          BIGSERIAL   PRIMARY KEY,
            table_name  VARCHAR(50) NOT NULL,
            record_id   INTEGER     NOT NULL,
            action      VARCHAR(10) NOT NULL,
            old_values  JSONB,
            new_values  JSONB,
            user_id     INTEGER     REFERENCES users(id),
            ip_address  INET,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX idx_audit_table_record ON audit_log(table_name, record_id)")

    # ── organic_items view (analytics — I-14, backend/CLAUDE.md §analytics) ──
    # Excludes exchange items from trend analytics. Revenue queries use items directly.
    op.execute("""
        CREATE VIEW organic_items AS
            SELECT * FROM items
            WHERE is_exchange_item = FALSE
              AND deleted_at IS NULL
    """)

    # ── Initial system_settings seed data ─────────────────────────────────────
    op.execute("""
        INSERT INTO system_settings (key, value, description) VALUES
            ('store_name',          'qstar',                          'Store display name'),
            ('receipt_footer',      'Thank you for shopping with us', 'Printed on receipts'),
            ('return_window_days',  '14',                             'Days after sale to allow returns'),
            ('exchange_window_days','30',                             'Days after sale to allow exchanges'),
            ('exchange_fee_amount', '0',                              'Exchange fee charged per item (NUMERIC)'),
            ('tax_rate',            '0',                              'Sales tax rate (0.00–1.00)'),
            ('phase_b_schedule_hour', '2',                           'UTC hour to run Phase B CV scheduler')
    """)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS organic_items")
    op.execute("DROP TABLE IF EXISTS audit_log CASCADE")
    op.execute("DROP TABLE IF EXISTS system_settings CASCADE")
    op.execute("DROP TABLE IF EXISTS job_queue CASCADE")
    op.execute("DROP TABLE IF EXISTS bill_history CASCADE")
    op.execute("DROP TABLE IF EXISTS exchanges CASCADE")
    op.execute("DROP TABLE IF EXISTS return_items CASCADE")
    op.execute("DROP TABLE IF EXISTS returns CASCADE")
    op.execute("DROP TABLE IF EXISTS sale_items CASCADE")
    op.execute("DROP TABLE IF EXISTS sales CASCADE")
    op.execute("DROP TABLE IF EXISTS items CASCADE")
    op.execute("DROP TABLE IF EXISTS customers CASCADE")
    op.execute("DROP TABLE IF EXISTS users CASCADE")
    op.execute("DROP TYPE IF EXISTS job_status_enum CASCADE")
    op.execute("DROP TYPE IF EXISTS job_type_enum CASCADE")
    op.execute("DROP TYPE IF EXISTS bill_event_type_enum CASCADE")
    op.execute("DROP TYPE IF EXISTS exchange_status_enum CASCADE")
    op.execute("DROP TYPE IF EXISTS returned_item_condition_enum CASCADE")
    op.execute("DROP TYPE IF EXISTS return_status_enum CASCADE")
    op.execute("DROP TYPE IF EXISTS refund_method_enum CASCADE")
    op.execute("DROP TYPE IF EXISTS payment_type CASCADE")
    op.execute("DROP TYPE IF EXISTS item_status CASCADE")
    op.execute("DROP TYPE IF EXISTS item_condition CASCADE")
    op.execute("DROP TYPE IF EXISTS item_type CASCADE")
    op.execute("DROP TYPE IF EXISTS item_category CASCADE")
    op.execute("DROP TYPE IF EXISTS user_role CASCADE")
