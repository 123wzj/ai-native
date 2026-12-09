"""Local operator commands for invite issuance and reversible catalog refresh."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from ai_native.config import get_settings
from ai_native.db.core import database
from ai_native.db.models import Game, User
from ai_native.runtime.showcase import SHOWCASE_OWNER
from ai_native.services.audit import audit, make_invite
from ai_native.services.security import EMAIL


def main() -> None:
    cli = argparse.ArgumentParser()
    commands = cli.add_subparsers(dest='command', required=True)
    invite = commands.add_parser('invite')
    invite.add_argument('email')
    archive = commands.add_parser('archive-legacy')
    archive.add_argument('--snapshot', type=Path, required=True)
    args = cli.parse_args()
    factory = database(get_settings().database_url)
    if args.command == 'invite':
        email = args.email.strip().casefold()
        if not EMAIL.fullmatch(email):
            cli.error('invalid email address')
        with factory.begin() as db:
            if db.scalar(select(User.id).where(User.email_normalized == email)):
                cli.error('email already belongs to a registered account')
            token = make_invite(db, email)
        print(token)
        return
    with factory.begin() as db:
        old = db.scalars(select(Game).where(Game.owner_id != SHOWCASE_OWNER, Game.visibility != 'archived')
                         .with_for_update()).all()
        snapshot = {'created_at': datetime.now(timezone.utc).isoformat(),
                    'games': [{'id': game.id, 'previous': game.visibility,
                               'version_id': game.published_version_id} for game in old]}
        with args.snapshot.open('x', encoding='utf8') as stream:
            json.dump(snapshot, stream, ensure_ascii=False, indent=2)
        for game in old:
            audit(db, 'ops.archive_legacy', version=game.published_version_id,
                  data={'game_id': game.id, 'old': game.visibility, 'new': 'archived'})
            game.visibility = 'archived'
    print(f'Archived {len(old)} games; recorded original visibility in {args.snapshot}')


if __name__ == '__main__':
    main()
