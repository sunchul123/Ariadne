from pydantic import BaseModel, Field, field_validator


class UserLogin(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=72)

    @field_validator("password")
    @classmethod
    def password_bytes(cls, value):
        if len(value.encode()) > 72 or "\0" in value:
            raise ValueError("密码格式无效")
        return value


class UserRegister(UserLogin):
    email: str = Field(min_length=3, max_length=120)
