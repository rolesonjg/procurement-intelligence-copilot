from app.core.security import hash_password,verify_password

def test_hash_roundtrip():
    h=hash_password("correct-horse-123")
    assert verify_password("correct-horse-123",h)
    assert not verify_password("wrong-password",h)
