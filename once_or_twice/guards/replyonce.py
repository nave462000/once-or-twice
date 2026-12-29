"""replyonce: runs each effect at most once per order or message."""

import asyncio

from . import LIBRARY, Guard, Setup

DOCS = "https://github.com/shmindmaster/faultplane/blob/77c959bc1ea032cac0bdae0bf74b547d3da3bec4/packages/replyonce/README.md"

GUARD = Guard(
    name="replyonce",
    maker="Sarosh Hussain",
    home="https://github.com/shmindmaster/faultplane/tree/main/packages/replyonce",
    licence="Apache-2.0",
    version="0.2.1",
    kind=LIBRARY,
    source="pypi:replyonce==0.2.1",
    install=("pip install --only-binary :all: 'replyonce[redis]==0.2.1'",),
    needs=("redis",),
    good_at="It won't run without an identity, so there is no default to get wrong. Every answer says if it was a repeat.",
    remembers="for seven days, in Redis or Postgres.",
    setups=(
        Setup(
            key="default",
            ids=True,
            how="once(Key(order, tool, details)) with Redis, one of the two stores its docs suggest for production.",
            caller_must="Give the ID of the order or message each action is for, the same on every retry. It won't run without.",
            if_nothing_was_saved="The retry is held until a person, or a look-up you write, settles it.",
            docs=f"{DOCS}#30-second-quickstart",
        ),
    ),
)


def wrap(setup, folder, act, tool):
    import redis.asyncio as redis
    from replyonce import Key, ReplyOnce
    from replyonce.stores.redis import RedisStore

    async def book(details, request_id):
        store = RedisStore(redis.Redis(unix_socket_path=str(folder / "redis.sock")))
        result = await ReplyOnce(store).once(Key(request_id, tool, details), lambda _: asyncio.to_thread(act, details))
        if not result.ok:
            raise RuntimeError(result.status)
        return {"status": result.status, **result.value}

    return lambda details, request_id: asyncio.run(book(details, request_id))
