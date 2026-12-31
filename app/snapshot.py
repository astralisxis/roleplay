"""Offline logical snapshots of a dedicated app schema. Use encrypted storage."""
import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from psycopg import sql

from .config import ROOT
from .database import migrate

# FK order. The backward reference from characters to its version is deferred.
TABLES='''users user_age_consents admin_audit_logs app_settings ai_models characters character_versions
character_tags chats story_branches generation_jobs messages branch_summaries memories relationship_states
relationship_events memory_jobs token_accounts token_transactions token_reservations token_packages payment_orders
promo_codes daily_rewards author_follows character_reactions comments reports moderation_events analytics_events
media_assets notifications editorial_collections editorial_collection_characters platform_settings setting_revisions
moderation_jobs moderation_decisions published_stories infrastructure_costs service_usage'''.split()

def schema(db):
    tables={r['tablename'] for r in db.execute('SELECT tablename FROM pg_tables WHERE schemaname=current_schema()')}
    if tables!=set(TABLES)|{'schema_migrations','sessions','limits','memory_vectors'}:
        raise ValueError('Unexpected database schema')
    return {r['name']:r['checksum'] for r in db.execute('SELECT name,checksum FROM schema_migrations')}


def media_keys(db):
    for row in db.execute('SELECT storage_key FROM media_assets WHERE storage_key IS NOT NULL'):
        key=row['storage_key']
        if not re.fullmatch(r'[a-f0-9]{32}\.(jpg|mp3)',key):
            raise ValueError('Invalid media key')
        yield key


def backup(db,config,archive:Path):
    media=config.media_storage_dir.resolve()
    archive=archive.resolve()
    if archive.is_relative_to(ROOT) or archive.is_relative_to(media):
        raise ValueError('Choose an encrypted location outside the project and media root')
    with db.transaction(),ZipFile(archive,'x',ZIP_DEFLATED,allowZip64=True) as z:
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        manifest={'schema':schema(db),'sequences':{}}
        for name in TABLES:
            with db.cursor().copy(sql.SQL('COPY {} TO STDOUT').format(sql.Identifier(name))) as rows,z.open(name+'.copy','w',force_zip64=True) as f:
                for chunk in rows:
                    f.write(chunk)
        for r in db.execute("SELECT sequencename,last_value FROM pg_sequences WHERE schemaname=current_schema()"):
            manifest['sequences'][r['sequencename']]=r['last_value']
        for key in media_keys(db):
            file=media/key
            if file.resolve().parent!=media or file.is_symlink():
                raise ValueError('Unsafe media path')
            z.write(file,'media/'+key)
        z.writestr('manifest.json',json.dumps(manifest))


def restore(db,config,archive:Path):
    media=config.media_storage_dir.resolve()
    if config.environment=='production' or media.exists() or media.is_relative_to(ROOT):
        raise ValueError('Requires non-production config and a new external media directory')
    if db.execute('SELECT 1 FROM pg_tables WHERE schemaname=current_schema() LIMIT 1').fetchone():
        raise ValueError('Restore target must be an empty dedicated schema')
    with ZipFile(archive) as z,TemporaryDirectory(dir=media.parent) as tmp,db.transaction():
        manifest=json.loads(z.read('manifest.json'))
        migrate(db)
        if schema(db)!=manifest['schema']:
            raise ValueError('Restore requires the same migration set')
        db.execute('DELETE FROM token_packages')
        db.execute('SET CONSTRAINTS ALL DEFERRED')
        for name in TABLES:
            with db.cursor().copy(sql.SQL('COPY {} FROM STDIN').format(sql.Identifier(name))) as rows,z.open(name+'.copy') as f:
                while chunk:=f.read(1024*1024):
                    rows.write(chunk)
        db.execute('SET CONSTRAINTS ALL IMMEDIATE')
        for r in db.execute('SELECT sequencename FROM pg_sequences WHERE schemaname=current_schema()').fetchall():
            name=r['sequencename']
            value=manifest['sequences'][name]
            if value is not None:
                db.execute('SELECT setval(%s::regclass,%s,true)',(name,value))
        if db.execute('SELECT 1 FROM reconciliation WHERE balance<>ledger OR reserved<>held LIMIT 1').fetchone():
            raise ValueError('Ledger reconciliation failed')
        staged=Path(tmp)/'ready'
        staged.mkdir()
        for key in media_keys(db):
            with z.open('media/'+key) as src,(staged/key).open('xb') as dst:
                shutil.copyfileobj(src,dst)
        # Publish media only after constraints, CRC and ledger checks.
        staged.rename(media)
