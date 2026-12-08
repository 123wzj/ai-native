import argparse
import json

from ai_native.config import get_settings
from ai_native.db.core import database
from ai_native.db.models import RuntimeIncident
from ai_native.runtime.verify import run_browser
from ai_native.services.security import sha256
from ai_native.storage.s3 import ObjectStore, StorageError


def replay(storage: ObjectStore, context_key: str | None) -> str:
    if not context_key:
        return 'insufficient_context'
    try:
        context = json.loads(storage.get(context_key, 64 * 1024))
        entry = storage.get(context['entry_key'])
        if (
            sha256(entry) != context['artifact_sha256']
            or not isinstance(context.get('seed'), int)
            or not context['inputs']
            or not context['summary']
        ):
            return 'insufficient_context'
        width, height = context['viewport']
        errors = run_browser(entry, context['inputs'], {'width': width, 'height': height})
    except (StorageError, KeyError, ValueError, TypeError):
        return 'insufficient_context'
    from ai_native.main import redact

    matches = any(
        redact(error) in context['summary'] or context['summary'] in redact(error) for error in errors
    )
    return 'reproduced' if matches else 'not_reproduced'


def main() -> None:
    parser = argparse.ArgumentParser(description='Replay a recorded game incident')
    parser.add_argument('incident_id')
    arguments = parser.parse_args()
    settings = get_settings()
    factory = database(settings.database_url)
    with factory.begin() as db:
        incident = db.get(RuntimeIncident, arguments.incident_id)
        if not incident:
            parser.error('incident not found')
        incident.replay_status = replay(ObjectStore(settings), incident.replay_context_key)
        print(json.dumps({'incident_id': incident.id, 'status': incident.replay_status}))


if __name__ == '__main__':
    main()
