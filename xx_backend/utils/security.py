from passlib.context import CryptContext

password_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def get_hash_password(password: str) -> str:
    return password_context.hash(password)


def verify_password(password, password_hash):
    if password_hash is None:
        password_context.dummy_verify()
        return False
    return password_context.verify(password, password_hash)
