"""Engine and session helpers."""

from sqlalchemy import select

from bughunter_db import User, create_engine, session_factory


async def test_sessions_keep_attributes_after_commit(database_url: str) -> None:
    engine = create_engine(database_url)
    try:
        assert engine.pool._pre_ping
        async with session_factory(engine)() as session:
            u = User(email="s@example.com", password_hash="h")
            session.add(u)
            await session.commit()
            assert u.email == "s@example.com"  # no reload needed: expire_on_commit=False
            await session.delete(await session.scalar(select(User)))
            await session.commit()
    finally:
        await engine.dispose()
