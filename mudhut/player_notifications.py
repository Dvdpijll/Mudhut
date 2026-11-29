"""The pack/version changes players need to hear about after a successful boot."""
import hashlib
import json

from .models import ServerSettings


def pack_fingerprint(settings: ServerSettings) -> str:
    # Host resources, access and presentation alone do not change a player's pack.
    # Snapshots include resolved packwiz metadata and generated custom packs.
    fields = ('type', 'version', 'loader_version', 'custom_jar', 'pack_source',
              'modrinth_project', 'modrinth_version', 'cf_slug', 'cf_file_id',
              'pack_url', 'pack_snapshot', 'custom_mods')
    values = settings.model_dump(include=set(fields))
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
