from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from relayd.common.settings import Settings
from relayd.controld.alerts import push
from relayd.controld.api import domains, holds, identities, info
from relayd.controld.api.deps import Deps
from relayd.controld.controller.queue import PostfixQueue
from relayd.controld.dnscheck import Resolver
from relayd.controld.mailu import MailuClient


def create_app(deps: Deps) -> FastAPI:
    app = FastAPI(title="Mail relay control API", version="1")
    app.state.deps = deps
    for module in (identities, holds, domains, info):
        app.include_router(module.router, prefix="/api/v1")
        app.include_router(module.router, prefix="/panel/api/v1", include_in_schema=False)
    app.mount("/panel", StaticFiles(directory=Path(__file__).parent / "panel", html=True), name="panel")
    return app


def from_environment() -> FastAPI:
    import os
    import shlex

    settings = Settings.load()
    prefix = shlex.split(os.environ.get("POSTFIX_EXEC", ""))
    push.start(settings)
    return create_app(Deps(
        settings=settings,
        mailu=MailuClient(settings.mailu_url, settings.mailu_token),
        queue=PostfixQueue(prefix),
        resolver=Resolver(),
    ))
