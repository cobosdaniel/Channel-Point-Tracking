-- Local development schema for Streamer-Social.
--
-- The production database (hosted on Railway) was created by hand and this
-- repo has never had a migration file — these CREATE TABLEs are reverse
-- engineered from the queries in backend/app/db.py, not exported from
-- production. They're enough to run the app locally end-to-end, but if you
-- need byte-for-byte parity with prod, diff this against
-- `SHOW CREATE TABLE <name>` on the real database.
--
-- The `sessions` table (login sessions) is NOT included here — the app
-- creates it itself on startup via db.py's _ensure_sessions_table().

CREATE TABLE IF NOT EXISTS streamers (
    twitch_user_id VARCHAR(64)  NOT NULL PRIMARY KEY,
    login          VARCHAR(255) NOT NULL,
    client_id      VARCHAR(255) NOT NULL,
    tracking_enabled         TINYINT(1)  NOT NULL DEFAULT 1,
    tracking_disabled_reason VARCHAR(16) DEFAULT NULL,
    last_active_at           DATETIME    DEFAULT NULL,
    UNIQUE KEY uq_streamers_login (login)
);

CREATE TABLE IF NOT EXISTS tokens (
    twitch_user_id VARCHAR(64) NOT NULL PRIMARY KEY,
    access_token   TEXT        NOT NULL,
    refresh_token  TEXT        NOT NULL,
    expires_in     INT         NOT NULL,
    scopes         VARCHAR(500) DEFAULT NULL,
    FOREIGN KEY (twitch_user_id) REFERENCES streamers(twitch_user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS stream_sessions (
    id                    INT AUTO_INCREMENT PRIMARY KEY,
    twitch_user_id        VARCHAR(64) NOT NULL,
    started_at            DATETIME    NOT NULL,
    ended_at              DATETIME    DEFAULT NULL,
    accounting_uncertain TINYINT(1) NOT NULL DEFAULT 0,
    rules_version         INT NOT NULL DEFAULT 1,
    finalized_at          DATETIME DEFAULT NULL,
    scheduled_day         VARCHAR(8)  DEFAULT NULL,
    counts_toward_streak  TINYINT(1)  NOT NULL DEFAULT 1,
    required_day          TINYINT(1)  NOT NULL DEFAULT 1,
    KEY idx_stream_sessions_user_started (twitch_user_id, started_at),
    KEY idx_stream_sessions_user_ended   (twitch_user_id, ended_at),
    FOREIGN KEY (twitch_user_id) REFERENCES streamers(twitch_user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS redemptions (
    event_id       VARCHAR(64)  NOT NULL PRIMARY KEY,
    twitch_user_id VARCHAR(64)  NOT NULL,
    user_id        VARCHAR(64)  NOT NULL,
    user_name      VARCHAR(255) NOT NULL,
    reward_id      VARCHAR(64)  NOT NULL,
    reward_title   VARCHAR(255) NOT NULL,
    redeemed_at    DATETIME     NOT NULL,
    status         VARCHAR(32)  NOT NULL,
    session_id     INT          DEFAULT NULL,
    recorded_at    DATETIME(6)  NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
    reward_cost    INT UNSIGNED DEFAULT NULL,
    KEY idx_redemptions_user_redeemed (twitch_user_id, redeemed_at),
    KEY idx_redemptions_user_reward   (twitch_user_id, reward_id),
    KEY idx_redemptions_channel_viewer (twitch_user_id, user_id, redeemed_at),
    KEY idx_redemptions_session       (session_id),
    FOREIGN KEY (twitch_user_id) REFERENCES streamers(twitch_user_id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES stream_sessions(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS viewer_streaks (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    twitch_user_id    VARCHAR(64)  NOT NULL,
    viewer_twitch_id  VARCHAR(64)  NOT NULL,
    user_name         VARCHAR(255) NOT NULL,
    reward_title      VARCHAR(255) NOT NULL,
    current_streak    INT          NOT NULL DEFAULT 0,
    longest_streak    INT          NOT NULL DEFAULT 0,
    previous_streak   INT          DEFAULT NULL,
    last_session_id   INT          DEFAULT NULL,
    lost_at           DATETIME     DEFAULT NULL,
    lost_session_id   INT          DEFAULT NULL,
    recovery_used TINYINT(1) NOT NULL DEFAULT 0,
    free_recovery_closed TINYINT(1) NOT NULL DEFAULT 0,
    recovery_reserved VARCHAR(64) DEFAULT NULL,
    free_recovery_pending TINYINT(1) NOT NULL DEFAULT 0,
    free_recovery_baseline INT NOT NULL DEFAULT 0,
    updated_at        TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_viewer_streaks (twitch_user_id, viewer_twitch_id, reward_title),
    FOREIGN KEY (twitch_user_id) REFERENCES streamers(twitch_user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS streak_recovery_rewards (
    twitch_user_id VARCHAR(64) PRIMARY KEY,
    reward_id VARCHAR(64) NOT NULL
);

CREATE TABLE IF NOT EXISTS streak_recovery_attempts (
    event_id VARCHAR(64) PRIMARY KEY,
    twitch_user_id VARCHAR(64) NOT NULL,
    viewer_id VARCHAR(64) NOT NULL,
    reward_id VARCHAR(64) NOT NULL,
    lost_session_id INT DEFAULT NULL,
    restore_count INT NOT NULL DEFAULT 0,
    baseline_streak INT NOT NULL DEFAULT 0,
    redeemed_at DATETIME NOT NULL,
    result VARCHAR(16) DEFAULT NULL,
    completed_at DATETIME DEFAULT NULL,
    KEY idx_recovery_pending (twitch_user_id, result, redeemed_at),
    KEY idx_recovery_loss (twitch_user_id, viewer_id, lost_session_id)
);

CREATE TABLE IF NOT EXISTS streak_schedules (
    twitch_user_id VARCHAR(64)  NOT NULL PRIMARY KEY,
    scheduled_days TEXT         DEFAULT NULL,
    timezone       VARCHAR(64)  DEFAULT NULL,
    reward_title   VARCHAR(255) DEFAULT NULL,
    reward_1st     VARCHAR(255) DEFAULT NULL,
    reward_2nd     VARCHAR(255) DEFAULT NULL,
    reward_3rd     VARCHAR(255) DEFAULT NULL,
    reward_lurker  VARCHAR(255) DEFAULT NULL,
    updated_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (twitch_user_id) REFERENCES streamers(twitch_user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS stream_correction_requests (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    twitch_user_id VARCHAR(64) NOT NULL,
    kind VARCHAR(32) NOT NULL,
    stream_started_at DATETIME NOT NULL,
    details TEXT NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'pending',
    created_at DATETIME NOT NULL,
    reviewed_at DATETIME DEFAULT NULL,
    reviewed_by VARCHAR(128) DEFAULT NULL,
    review_note TEXT,
    changes JSON,
    KEY idx_corrections_channel (twitch_user_id, id),
    KEY idx_corrections_status (status, id)
);

CREATE TABLE IF NOT EXISTS stream_segments (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    session_id INT NOT NULL,
    started_at DATETIME NOT NULL,
    ended_at DATETIME DEFAULT NULL,
    UNIQUE KEY uq_segment_start (session_id, started_at),
    FOREIGN KEY (session_id) REFERENCES stream_sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS stream_samples (
    session_id INT NOT NULL,
    sampled_at DATETIME NOT NULL,
    viewer_count INT UNSIGNED NOT NULL,
    game_id VARCHAR(64) DEFAULT NULL,
    game_name VARCHAR(255) DEFAULT NULL,
    PRIMARY KEY (session_id, sampled_at),
    FOREIGN KEY (session_id) REFERENCES stream_sessions(id) ON DELETE CASCADE
);
