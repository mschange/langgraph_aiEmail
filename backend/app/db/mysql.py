# ============================================================================
# 数据库连接层（异步 MySQL）
#
# 这个模块对外提供三样东西：
#   engine            异步引擎，内部持有连接池
#   AsyncSessionLocal 会话工厂，每次调用产出一个独立的 AsyncSession
#   get_db            FastAPI 依赖，负责「取会话 -> 交给路由 -> 收尾」
#   Base              所有 ORM 模型的声明基类
#
# 为什么全链路用 async 而不是同步 SQLAlchemy：
#   FastAPI 的路由是 async 的。如果在 async 路由里调同步数据库驱动，
#   整个事件循环会被这次 IO 阻塞住——期间所有其他请求都卡着不动。
#   用 asyncmy + AsyncSession 之后，等待数据库返回的那段时间
#   事件循环可以去处理别的请求，这才是 async 框架的意义所在。
# ============================================================================

from collections.abc import AsyncGenerator
from datetime import datetime, timezone

from sqlalchemy import DateTime, event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# ---------------------------------------------------------------------------
# 连接串
#
# 驱动前缀 mysql+asyncmy 决定了 SQLAlchemy 用哪个 DBAPI 实现，
# 写成 mysql:// 或 mysql+pymysql:// 会退化成同步驱动，
# 在 async 引擎里直接报错。
#
# 注意密码里如果含 @ : / ? 等字符，拼进 URL 会被当成结构符号解析错，
# 需要用 urllib.parse.quote_plus 转义。当前密码没有这类字符所以直接拼。
# ---------------------------------------------------------------------------
DATABASE_URL = (
    f"mysql+asyncmy://{settings.MYSQL_USER}:{settings.MYSQL_PASSWORD}"
    f"@{settings.MYSQL_HOST}:{settings.MYSQL_PORT}/{settings.MYSQL_DATABASE}"
)

# ---------------------------------------------------------------------------
# 引擎（含连接池）
#
# 引擎是模块级单例：整个进程共用一个连接池。
# 这是刻意的设计——连接池的价值就在于复用，如果每个请求建一个引擎，
# 等于每次都要重新握手认证，比不用池还慢，而且会迅速耗尽 MySQL 的
# max_connections。
# ---------------------------------------------------------------------------
engine: AsyncEngine = create_async_engine(
    DATABASE_URL,

    # --- 日志相关 ---
    echo=settings.MYSQL_ECHO,   # 是否输出 SQL 日志（开发时设为 True）
    echo_pool=False,            # 是否输出连接池日志

    # --- 连接池参数 ---
    # 四个值的含义和取值理由见 app/core/config.py 的 MySQL 段。
    pool_size=settings.MYSQL_POOL_SIZE,
    max_overflow=settings.MYSQL_MAX_OVERFLOW,
    pool_timeout=settings.MYSQL_POOL_TIMEOUT,
    pool_recycle=settings.MYSQL_POOL_RECYCLE,  # 避免 MySQL 8 小时空闲断连

    # 取连接前先发一次 ping。
    # 这是 pool_recycle 之外的第二道保险：recycle 只能按「存活时长」判断，
    # 但连接也可能因为 MySQL 重启、网络闪断、防火墙掐空闲连接而提前失效。
    # pre_ping 在真正交给业务之前验一次，失效就丢弃重建，
    # 代价是每次取连接多一个极轻量的往返。
    pool_pre_ping=True,

    # --- 其他 ---
    connect_args={
        # 必须用 utf8mb4 而不是 utf8。
        # MySQL 的 utf8 是个历史遗留的三字节实现，存不下 emoji 和部分生僻字，
        # 邮件正文里出现这类字符会直接报 "Incorrect string value" 而插入失败。
        "charset": "utf8mb4",
    },
)

# ---------------------------------------------------------------------------
# 会话工厂
# ---------------------------------------------------------------------------
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,

    # commit 之后不要把对象属性标记为「已过期」。
    #
    # 默认的 True 是同步时代的优化：commit 后属性失效，下次访问时
    # 重新查一遍以拿到数据库生成的默认值。同步下这次重查是隐式发生的，
    # 但在 async 下「隐式 IO」是不允许的——SQLAlchemy 无法在没有 await 的
    # 地方发起查询，于是抛 MissingGreenlet 错误。
    #
    # 设成 False 之后，commit 完的对象仍持有内存里的值可以直接读，
    # 代价是数据库端触发器/默认值造成的变化不会自动反映到对象上。
    # 本项目的时间戳默认值由 Python 侧的 lambda 生成（见 models.py），
    # commit 前就已经在对象上了，所以没有影响。
    expire_on_commit=False,

    # 关闭自动 flush，改由仓储层在需要的地方显式 await session.flush()。
    # 自动 flush 会在「看起来只是读属性」的地方偷偷发 SQL，
    # 在 async 下既难预测又容易触发上面那个 MissingGreenlet。
    autoflush=False,

    # SQLAlchemy 2.0 已忽略此参数，手动提交本就是默认行为
    autocommit=False,
)


class Base(DeclarativeBase):
    """ORM 声明基类。

    所有模型都继承它，SQLAlchemy 通过它收集元数据（Base.metadata），
    init_db 里的 create_all 就是拿这份元数据去建表的。

    必须全项目共用同一个 Base：如果两个模块各自定义 Base，
    它们的 metadata 是两份互不相干的表集合，create_all 只会建其中一份，
    表现为「模型写了但表没建出来」。
    """
    pass


def naive_utc(value: datetime | None = None) -> datetime:
    """MySQL DATETIME 不存时区。写入前把 UTC 折成不带 tzinfo 的时间。"""
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        return current
    return current.astimezone(timezone.utc).replace(tzinfo=None)


def _strip_tz(_mapper, _connection, target) -> None:
    for prop in _mapper.column_attrs:
        column = prop.columns[0]
        if not isinstance(column.type, DateTime):
            continue
        value = getattr(target, prop.key, None)
        if isinstance(value, datetime) and value.tzinfo is not None:
            setattr(target, prop.key, naive_utc(value))


event.listen(Base, "before_insert", _strip_tz, propagate=True)
event.listen(Base, "before_update", _strip_tz, propagate=True)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖：为一次请求提供一个数据库会话。

    用法::

        @router.get("/emails")
        async def list_emails(db: AsyncSession = Depends(get_db)):
            ...

    三段结构的含义：
      async with AsyncSessionLocal()  请求开始时开会话，
                                      无论成功失败，结束时都会 close 归还连接
      yield session                   把会话交给路由函数，
                                      这里会「暂停」，等路由跑完才继续往下
      except -> rollback + raise      路由抛异常时回滚，再把异常原样抛出去
                                      交给全局异常处理器翻译成统一响应

    为什么不在这里 commit：
      提交时机属于业务决策——一个请求里可能有多个写操作需要一起提交，
      也可能校验失败就不该提交。连接层擅自 commit 会破坏这种原子性，
      所以统一由 service / repository 层显式控制。

    为什么 rollback 之后要 re-raise 而不是吞掉：
      吞掉的话全局异常处理器收不到异常，客户端会拿到一个
      「HTTP 200 + data 为 null」的假成功响应，前端无从判断出错。
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """建表。由 app/main.py 的 startup 钩子调用。

    engine.begin() 开一个带事务的连接，块结束时自动提交，
    这样多条 CREATE TABLE 要么都成功要么都回滚，不会留下建了一半的库。

    run_sync 是 async 引擎调用同步 API 的桥：
    SQLAlchemy 的 DDL 元数据操作（create_all）内部是同步实现的，
    没有 async 版本；run_sync 把它放进 greenlet 里执行，
    使其能在事件循环中挂起/恢复而不阻塞整个 loop。

    重要限制：create_all 只对「不存在的表」执行 CREATE TABLE，
    已经存在的表一律跳过，不会做任何 ALTER。
    所以给模型新增字段后重启服务是看不到效果的，
    必须手动改表结构。
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
