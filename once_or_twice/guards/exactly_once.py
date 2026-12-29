"""exactly-once: a decorator that runs a function at most once per key."""

from . import LIBRARY, Guard, Setup

DOCS = "https://github.com/swarmproof/exactly-once/blob/06f1caeae654a5447bd3c896ef681603c08d1165"

GUARD = Guard(
    name="exactly-once",
    maker="Maroua Boudoukha",
    home="https://github.com/swarmproof/exactly-once",
    licence="MIT",
    version="0.2.2",
    kind=LIBRARY,
    source="pypi:exactly-once==0.2.2",
    install=("pip install --only-binary :all: exactly-once==0.2.2",),
    good_at="Its README warns about refusing too much: two real $50 charges must not collapse into one. Its own tests cover it.",
    remembers="for good, in SQLite, Redis or Postgres. We used SQLite.",
    setups=(
        Setup(
            key="default",
            names=False,
            how="@once(store) with no key, so it falls back to the arguments. Its README always passes a key.",
            caller_must="Nothing.",
            if_nothing_was_saved="The retry is held until a person, or a look-up you write, settles it.",
            docs=f"{DOCS}/src/exactly_once/keys.py",
        ),
        Setup(
            key="documented",
            names=True,
            how="@once(store, key=...) with a key made from the customer's request.",
            caller_must="Pass something that names the request, such as an order id, the same on every retry.",
            if_nothing_was_saved="The retry is held until a person, or a look-up you write, settles it.",
            docs=f"{DOCS}/README.md#quickstart",
        ),
    ),
)


def wrap(setup, folder, act, tool):
    from exactly_once import Store, once

    store = Store.sqlite(str(folder / "effects.db"))
    if setup == "default":

        @once(store)
        def book_room(**details):
            return act(details)

        return lambda details, name: book_room(**details)

    @once(store, key=lambda details, request: f"{tool}:{request}")
    def book_room_for(details, request):
        return act(details)

    return book_room_for
