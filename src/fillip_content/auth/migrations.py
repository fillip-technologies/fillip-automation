"""Ordered SQL migrations for dashboard administrator authentication."""

from __future__ import annotations

MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (
        1,
        "initial_admin_auth",
        [
            """
            CREATE TABLE IF NOT EXISTS admins (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
                email VARCHAR(254) NOT NULL,
                username VARCHAR(64) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                display_name VARCHAR(120) NOT NULL DEFAULT '',
                is_active TINYINT(1) NOT NULL DEFAULT 1,
                created_at DATETIME(6) NOT NULL,
                updated_at DATETIME(6) NOT NULL,
                last_login_at DATETIME(6) NULL,
                UNIQUE KEY uq_admins_email (email),
                UNIQUE KEY uq_admins_username (username)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS admin_sessions (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
                admin_id BIGINT UNSIGNED NOT NULL,
                token_hash CHAR(64) NOT NULL,
                created_at DATETIME(6) NOT NULL,
                expires_at DATETIME(6) NOT NULL,
                last_seen_at DATETIME(6) NULL,
                revoked_at DATETIME(6) NULL,
                ip_address VARCHAR(128) NOT NULL DEFAULT '',
                user_agent VARCHAR(512) NOT NULL DEFAULT '',
                UNIQUE KEY uq_admin_sessions_token_hash (token_hash),
                KEY ix_admin_sessions_admin_id (admin_id),
                KEY ix_admin_sessions_expires_at (expires_at),
                CONSTRAINT fk_admin_sessions_admin
                    FOREIGN KEY (admin_id) REFERENCES admins (id)
                    ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS admin_login_failures (
                throttle_key CHAR(64) NOT NULL PRIMARY KEY,
                failed_count INT UNSIGNED NOT NULL DEFAULT 0,
                first_failed_at DATETIME(6) NOT NULL,
                last_failed_at DATETIME(6) NOT NULL,
                locked_until DATETIME(6) NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
        ],
    ),
]
