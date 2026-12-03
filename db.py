"""Pool PostgreSQL com reconexão automática (Render Free suspende a instância; o Supabase derruba conexões ociosas)."""
import os, time, threading
from contextlib import contextmanager
import psycopg2, psycopg2.extras, psycopg2.pool

_pool = None
_lock = threading.Lock()
_last_used = {}
IDLE_PING = 20  # segundos


def _make_pool():
    return psycopg2.pool.ThreadedConnectionPool(
        1, int(os.getenv("DB_POOL_MAX", "4")), os.environ["DATABASE_URL"],
        connect_timeout=10, keepalives=1, keepalives_idle=30, keepalives_interval=10,
        keepalives_count=3, application_name="pioh-hrg",
        cursor_factory=psycopg2.extras.RealDictCursor)


def _get_pool():
    global _pool
    with _lock:
        if _pool is None or _pool.closed:
            _pool = _make_pool()
        return _pool


def reset_pool():
    global _pool
    with _lock:
        if _pool is not None:
            try:
                _pool.closeall()
            except Exception:
                pass
        _pool = None
        _last_used.clear()


def _checkout():
    for attempt in range(3):
        try:
            pool = _get_pool()
            c = pool.getconn()
            if c.closed:
                pool.putconn(c, close=True)
                raise psycopg2.InterfaceError("closed")
            if time.time() - _last_used.get(id(c), 0) > IDLE_PING:
                with c.cursor() as cur:
                    cur.execute("select 1")
                c.rollback()
            return pool, c
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            reset_pool()
            if attempt == 2:
                raise
            time.sleep(0.5 * (attempt + 1))


@contextmanager
def transaction(user_id=None):
    """Abre transação; commit ao final, rollback em erro. Define app.user_id para auditoria."""
    pool, c = _checkout()
    broken = False
    try:
        with c.cursor() as cur:
            if user_id:
                cur.execute("select set_config('app.user_id', %s, true)", (str(user_id),))
            yield cur
        c.commit()
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        broken = True
        raise
    except Exception:
        c.rollback()
        raise
    finally:
        _last_used[id(c)] = time.time()
        try:
            pool.putconn(c, close=broken or c.closed)
        except Exception:
            pass


def query(sql, params=None):
    with transaction() as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else []


def one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None
