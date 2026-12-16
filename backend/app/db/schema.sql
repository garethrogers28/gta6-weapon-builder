-- GTA 6 Weapon Builder: catalogue and evidence schema
--
-- The reasoning behind this design is in docs/database-design.md.
--
-- How the schema is organised:
-- * Every fact table links to its own evidence record, so each fact can be
--   traced to the source that supports it.
-- * Whether evidence is verified is decided by its reviews in
--   evidence_reviews, never by the fact table.
-- * Rows are only ever added. Corrections are new rows, so the original
--   claim and every review of it are kept. The one exception is
--   weapon_images.is_main (see that table).
--
-- What this file cannot enforce:
-- * CHECK constraints can only see one row. Rules that span several rows or
--   tables (for example, "each evidence record supports exactly one fact")
--   are checked by the backend when data is loaded.
-- * SQLite ignores foreign keys unless each connection runs
--   "PRAGMA foreign_keys = ON". The backend connection code must do this.
--
-- STRICT tables reject values of the wrong type. They need SQLite 3.37 or later.
--
-- Decimal numbers are stored as TEXT so that values are kept exactly as
-- shown, without floating-point rounding.


-- ---------------------------------------------------------------------------
-- Evidence and reviews
-- ---------------------------------------------------------------------------

-- One source's support for one fact. The same source can support several
-- facts, but each fact gets its own evidence record.
CREATE TABLE evidence (
    id INTEGER PRIMARY KEY,
    source_name TEXT NOT NULL CHECK (trim(source_name) <> ''),
    source_url TEXT NOT NULL CHECK (trim(source_url) <> ''),
    source_type TEXT NOT NULL CHECK (
        source_type IN ('official_rockstar', 'gameplay_capture', 'community_source')
    ),

    -- 'unknown' never means 'all'. 'all' is used only when the source itself
    -- says the fact applies to every version or platform.
    version_scope TEXT NOT NULL DEFAULT 'unknown' CHECK (
        version_scope IN ('specific', 'all', 'unknown')
    ),
    game_version_id INTEGER REFERENCES game_versions (id),
    platform_scope TEXT NOT NULL DEFAULT 'unknown' CHECK (
        platform_scope IN ('specific', 'all', 'unknown')
    ),
    platform_id INTEGER REFERENCES platforms (id),

    -- Descriptive only. Not used to filter evidence.
    game_context TEXT,
    -- Describes the source, such as the relevant passage or timestamp.
    notes TEXT,

    CONSTRAINT game_version_matches_scope CHECK (
        (version_scope = 'specific' AND game_version_id IS NOT NULL)
        OR (version_scope <> 'specific' AND game_version_id IS NULL)
    ),
    CONSTRAINT platform_matches_scope CHECK (
        (platform_scope = 'specific' AND platform_id IS NOT NULL)
        OR (platform_scope <> 'specific' AND platform_id IS NULL)
    )
) STRICT;

-- Each review of an evidence record is a separate row, even when the result
-- is unchanged, so the review history is never overwritten. Evidence with no
-- reviews is unreviewed. The current status is the review with the latest
-- date_checked; on the same date, the review with the highest id wins.
CREATE TABLE evidence_reviews (
    id INTEGER PRIMARY KEY,
    evidence_id INTEGER NOT NULL REFERENCES evidence (id),
    review_status TEXT NOT NULL CHECK (
        review_status IN ('inconclusive', 'verified', 'rejected')
    ),
    -- date() returns NULL for text it cannot read and normalises impossible
    -- dates such as 2026-02-30, so only real dates in YYYY-MM-DD format match.
    date_checked TEXT NOT NULL CONSTRAINT date_checked_is_valid_date CHECK (
        date(date_checked) IS date_checked
    ),
    notes TEXT,
    -- Other evidence this decision relies on, such as a contradicting claim.
    decision_evidence_id INTEGER REFERENCES evidence (id),

    CONSTRAINT reason_required_unless_verified CHECK (
        review_status = 'verified' OR trim(coalesce(notes, '')) <> ''
    ),
    CONSTRAINT decision_evidence_is_another_record CHECK (
        decision_evidence_id IS NULL OR decision_evidence_id <> evidence_id
    )
) STRICT;


-- ---------------------------------------------------------------------------
-- Game versions and platforms
-- ---------------------------------------------------------------------------

-- Fixed labels prevent the same version or platform being written two
-- different ways, which would stop evidence from matching.
CREATE TABLE game_versions (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL UNIQUE CHECK (trim(label) <> ''),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;

CREATE TABLE platforms (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (trim(name) <> ''),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;


-- ---------------------------------------------------------------------------
-- Weapons
-- ---------------------------------------------------------------------------

-- A weapon is admitted on two separate facts: that it appears in GTA 6, and
-- that it is a base weapon rather than a variant. Its name, category,
-- ratings and images are separate facts with their own evidence.
CREATE TABLE weapons (
    id INTEGER PRIMARY KEY,
    appearance_evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id),
    base_weapon_evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;

CREATE TABLE weapon_names (
    id INTEGER PRIMARY KEY,
    weapon_id INTEGER NOT NULL REFERENCES weapons (id),
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;

-- An official category label. This does not say which weapons belong to it.
CREATE TABLE categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (trim(name) <> ''),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;

-- The separate claim that a weapon belongs to a category. Several claims
-- for the same weapon can coexist until a review resolves them.
CREATE TABLE weapon_categories (
    id INTEGER PRIMARY KEY,
    weapon_id INTEGER NOT NULL REFERENCES weapons (id),
    category_id INTEGER NOT NULL REFERENCES categories (id),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;


-- ---------------------------------------------------------------------------
-- Ratings
-- ---------------------------------------------------------------------------

-- A stat label exactly as the game displays it.
CREATE TABLE stat_definitions (
    id INTEGER PRIMARY KEY,
    display_name TEXT NOT NULL CHECK (trim(display_name) <> ''),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;

-- Numbers can be compared or combined only when they use the same verified
-- scale. Higher numbers are not assumed to be better, so the better
-- direction needs its own evidence.
CREATE TABLE rating_scales (
    id INTEGER PRIMARY KEY,
    description TEXT NOT NULL CHECK (trim(description) <> ''),
    better_direction TEXT NOT NULL CHECK (
        better_direction IN ('higher', 'lower', 'not_established')
    ),
    direction_evidence_id INTEGER UNIQUE REFERENCES evidence (id),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id),

    CONSTRAINT direction_evidence_matches_direction CHECK (
        (better_direction = 'not_established' AND direction_evidence_id IS NULL)
        OR (better_direction <> 'not_established' AND direction_evidence_id IS NOT NULL)
    )
) STRICT;

-- What the game displayed for one stat on one weapon.
--   value       - display_value holds the exact characters shown.
--                 numeric_value is stored only when that text is a number.
--   bar         - a graphic only. Bars are never converted into numbers.
--   unavailable - the game explicitly shows the stat as unavailable.
CREATE TABLE base_ratings (
    id INTEGER PRIMARY KEY,
    weapon_id INTEGER NOT NULL REFERENCES weapons (id),
    stat_id INTEGER NOT NULL REFERENCES stat_definitions (id),
    presentation TEXT NOT NULL CHECK (
        presentation IN ('value', 'bar', 'unavailable')
    ),
    display_value TEXT,
    numeric_value TEXT,
    -- Optional: a number can be displayed before its scale is verified.
    scale_id INTEGER REFERENCES rating_scales (id),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id),

    -- id is already unique. This key exists so that attachment_effects can
    -- reference all three columns together and prove that its base rating
    -- belongs to the same weapon and stat.
    UNIQUE (id, weapon_id, stat_id),

    CONSTRAINT stored_values_match_presentation CHECK (
        (presentation = 'value' AND trim(coalesce(display_value, '')) <> '')
        OR (
            presentation <> 'value'
            AND display_value IS NULL
            AND numeric_value IS NULL
        )
    ),
    CONSTRAINT scale_requires_number CHECK (
        scale_id IS NULL OR numeric_value IS NOT NULL
    )
) STRICT;


-- ---------------------------------------------------------------------------
-- Attachments
-- ---------------------------------------------------------------------------

CREATE TABLE attachments (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;

-- An exact list of attachments on one weapon. A set of one attachment is
-- used for ordinary compatibility; a set of two or more is a combination.
-- Compatibility findings and effects always refer to an exact set, so an
-- effect recorded for one set is never applied to a different set.
CREATE TABLE attachment_sets (
    id INTEGER PRIMARY KEY,
    weapon_id INTEGER NOT NULL REFERENCES weapons (id),

    -- Lets attachment_effects prove that its set belongs to the same weapon.
    UNIQUE (id, weapon_id)
) STRICT;

-- The primary key stops an attachment appearing twice in the same set.
CREATE TABLE attachment_set_members (
    attachment_set_id INTEGER NOT NULL REFERENCES attachment_sets (id),
    attachment_id INTEGER NOT NULL REFERENCES attachments (id),

    PRIMARY KEY (attachment_set_id, attachment_id)
) STRICT;

-- Whether an exact set fits its weapon. This says nothing about ratings.
CREATE TABLE attachment_compatibility (
    id INTEGER PRIMARY KEY,
    attachment_set_id INTEGER NOT NULL REFERENCES attachment_sets (id),
    finding TEXT NOT NULL CHECK (
        finding IN ('compatible', 'incompatible', 'undetermined')
    ),
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id)
) STRICT;

-- What an exact attachment set does to one stat on its weapon.
--   final_rating   - the rating the game displays with the set fitted.
--   numeric_change - a change the game or an official source displays.
--                    It is never worked out by subtracting two ratings.
--   unchanged      - the stat is verified not to change.
--   unknown        - the effect was reviewed but is not established.
-- A calculation_method is only recorded when evidence establishes how the
-- change combines with the base rating. No stacking, rounding or caps are
-- assumed.
CREATE TABLE attachment_effects (
    id INTEGER PRIMARY KEY,
    weapon_id INTEGER NOT NULL REFERENCES weapons (id),
    attachment_set_id INTEGER NOT NULL,
    stat_id INTEGER NOT NULL REFERENCES stat_definitions (id),
    effect_kind TEXT NOT NULL CHECK (
        effect_kind IN ('final_rating', 'numeric_change', 'unchanged', 'unknown')
    ),
    base_rating_id INTEGER,

    final_display_value TEXT,
    final_numeric_value TEXT,
    final_scale_id INTEGER REFERENCES rating_scales (id),

    change_display_value TEXT,
    change_value TEXT,
    change_scale_id INTEGER REFERENCES rating_scales (id),

    calculation_method TEXT CHECK (calculation_method IN ('add_to_base')),
    method_evidence_id INTEGER UNIQUE REFERENCES evidence (id),

    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id),

    -- The set must belong to the same weapon as the effect.
    FOREIGN KEY (attachment_set_id, weapon_id)
        REFERENCES attachment_sets (id, weapon_id),
    -- The base rating must belong to the same weapon and stat as the effect.
    -- SQLite skips this check when base_rating_id is empty.
    FOREIGN KEY (base_rating_id, weapon_id, stat_id)
        REFERENCES base_ratings (id, weapon_id, stat_id),

    -- The columns each kind of effect must fill in or leave empty.
    CONSTRAINT columns_match_effect_kind CHECK (
        CASE effect_kind
            WHEN 'final_rating' THEN
                trim(coalesce(final_display_value, '')) <> ''
                AND change_display_value IS NULL
                AND change_value IS NULL
                AND change_scale_id IS NULL
                AND calculation_method IS NULL
            WHEN 'numeric_change' THEN
                trim(coalesce(change_display_value, '')) <> ''
                AND change_value IS NOT NULL
                AND final_display_value IS NULL
                AND final_numeric_value IS NULL
                AND final_scale_id IS NULL
            WHEN 'unchanged' THEN
                final_display_value IS NULL
                AND final_numeric_value IS NULL
                AND final_scale_id IS NULL
                AND change_display_value IS NULL
                AND change_value IS NULL
                AND change_scale_id IS NULL
                AND calculation_method IS NULL
            WHEN 'unknown' THEN
                base_rating_id IS NULL
                AND final_display_value IS NULL
                AND final_numeric_value IS NULL
                AND final_scale_id IS NULL
                AND change_display_value IS NULL
                AND change_value IS NULL
                AND change_scale_id IS NULL
                AND calculation_method IS NULL
        END
    ),
    CONSTRAINT final_scale_requires_number CHECK (
        final_scale_id IS NULL OR final_numeric_value IS NOT NULL
    ),
    CONSTRAINT method_and_evidence_given_together CHECK (
        (calculation_method IS NULL) = (method_evidence_id IS NULL)
    ),
    CONSTRAINT method_requires_base_rating CHECK (
        calculation_method IS NULL OR base_rating_id IS NOT NULL
    )
) STRICT;


-- ---------------------------------------------------------------------------
-- Images
-- ---------------------------------------------------------------------------

-- Image files are stored outside SQLite; asset_ref points to the file.
CREATE TABLE weapon_images (
    id INTEGER PRIMARY KEY,
    weapon_id INTEGER NOT NULL REFERENCES weapons (id),
    asset_ref TEXT NOT NULL CHECK (trim(asset_ref) <> ''),
    image_type TEXT NOT NULL CHECK (
        image_type IN ('artwork', 'screenshot', 'other')
    ),
    -- Our display preference, not a claim about the game, so it has no
    -- evidence. It is the only column in the schema that may be updated
    -- after a row is added; the rest of the row stays protected.
    is_main INTEGER NOT NULL CHECK (is_main IN (0, 1)),
    attribution TEXT,
    usage_permission TEXT NOT NULL CHECK (
        usage_permission IN ('allowed', 'not_allowed', 'unknown')
    ),
    permission_terms TEXT,
    -- Evidence that the image shows this weapon.
    image_evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence (id),
    attribution_evidence_id INTEGER UNIQUE REFERENCES evidence (id),
    permission_evidence_id INTEGER UNIQUE REFERENCES evidence (id),

    -- An image being publicly available online is not permission to host it.
    CONSTRAINT allowed_requires_permission_evidence CHECK (
        usage_permission <> 'allowed' OR permission_evidence_id IS NOT NULL
    )
) STRICT;

-- A partial index: uniqueness applies only to rows where is_main = 1, so a
-- weapon can have many images but only one main image. To change the main
-- image, set the old one to 0 before setting the new one to 1, in a single
-- transaction, so the weapon is never left without its main image.
CREATE UNIQUE INDEX one_main_image_per_weapon
    ON weapon_images (weapon_id)
    WHERE is_main = 1;
