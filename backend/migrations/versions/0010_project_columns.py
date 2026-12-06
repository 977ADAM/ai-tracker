"""Replace the project settings document with explicit PostgreSQL columns."""

from alembic import op

revision = "0010_project_columns"
down_revision = "0009_provider_costs"
branch_labels = None
depends_on = None

_LEGACY_SETTINGS = """
    jsonb_build_object(
        'name', p.name, 'brand', p.brand, 'site_url', p.site_url,
        'include_subdomains', p.include_subdomains, 'brand_description', p.brand_description,
        'brand_aliases', p.brand_aliases, 'connection_ids', p.connection_ids,
        'competitors', p.competitors, 'queries', p.queries,
        'yandex_enabled', COALESCE(p.search_settings #> '{yandex,enabled}', 'false'::jsonb),
        'yandex_region', COALESCE(p.search_settings #> '{yandex,region}', '213'::jsonb),
        'yandex_depth', COALESCE(p.search_settings #> '{yandex,depth}', '10'::jsonb)
    )
"""


def upgrade() -> None:
    op.execute("""
        ALTER TABLE projects
            ADD COLUMN name TEXT NOT NULL DEFAULT '',
            ADD COLUMN brand TEXT NOT NULL DEFAULT '',
            ADD COLUMN site_url TEXT NOT NULL DEFAULT '',
            ADD COLUMN include_subdomains BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN brand_description TEXT NOT NULL DEFAULT '',
            ADD COLUMN brand_aliases TEXT[] NOT NULL DEFAULT '{}',
            ADD COLUMN connection_ids TEXT[] NOT NULL DEFAULT '{}',
            ADD COLUMN competitors JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(competitors) = 'array'),
            ADD COLUMN queries JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(queries) = 'array'),
            ADD COLUMN search_settings JSONB NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(search_settings) = 'object')
    """)
    op.execute("""
        WITH stored AS (
            SELECT id, input_json::jsonb AS settings FROM projects
        )
        UPDATE projects AS p
        SET name = COALESCE(s.settings->>'name', s.settings->>'brand', ''),
            brand = COALESCE(s.settings->>'brand', ''),
            site_url = COALESCE(s.settings->>'site_url', ''),
            include_subdomains = COALESCE((s.settings->>'include_subdomains')::boolean, TRUE),
            brand_description = COALESCE(s.settings->>'brand_description', ''),
            brand_aliases = ARRAY(SELECT jsonb_array_elements_text(s.settings->'brand_aliases')),
            connection_ids = ARRAY(SELECT jsonb_array_elements_text(s.settings->'connection_ids')),
            competitors = COALESCE(s.settings->'competitors', '[]'::jsonb),
            queries = COALESCE(s.settings->'queries', '[]'::jsonb),
            search_settings = jsonb_build_object('yandex', jsonb_build_object(
                'enabled', COALESCE(s.settings->'yandex_enabled', 'false'::jsonb),
                'region', COALESCE(s.settings->'yandex_region', '213'::jsonb),
                'depth', COALESCE(s.settings->'yandex_depth', '10'::jsonb)
            ))
        FROM stored AS s
        WHERE p.id = s.id
    """)
    # Refuse to drop the original document if any of its stored values were lost or changed.
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1 FROM projects AS p
                CROSS JOIN LATERAL jsonb_each(p.input_json::jsonb) AS original(key, value)
                WHERE (({_LEGACY_SETTINGS})->original.key) IS DISTINCT FROM original.value
            ) THEN
                RAISE EXCEPTION 'Project fields could not be preserved during migration';
            END IF;
        END $$;
    """)
    op.execute("ALTER TABLE projects DROP COLUMN input_json")


def downgrade() -> None:
    op.execute("ALTER TABLE projects ADD COLUMN input_json TEXT")
    op.execute(f"UPDATE projects AS p SET input_json = ({_LEGACY_SETTINGS})::text")
    op.execute("""
        ALTER TABLE projects
            ALTER COLUMN input_json SET NOT NULL,
            DROP COLUMN name,
            DROP COLUMN brand,
            DROP COLUMN site_url,
            DROP COLUMN include_subdomains,
            DROP COLUMN brand_description,
            DROP COLUMN brand_aliases,
            DROP COLUMN connection_ids,
            DROP COLUMN competitors,
            DROP COLUMN queries,
            DROP COLUMN search_settings
    """)
