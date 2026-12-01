"""运行：python -m pytest tests  或  python tests/test_textfilter.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from livedict import textfilter as tf  # noqa: E402


def test_normalize():
    assert tf.normalize("  hello\n   world\t ") == "hello world"


def test_ignore():
    assert tf.should_ignore("")
    assert tf.should_ignore("12345")
    assert tf.should_ignore("这是一段中文 with a")
    assert not tf.should_ignore("diffusion policy")
    assert not tf.should_ignore("LoRA 微调")


def test_sensitive():
    for s in [
        "sk-ant-api03-abcdefghijklmnop",
        "ghp_ABCDEFGHIJKLMNOPQRSTUVWX",
        "AKIAIOSFODNN7EXAMPLE",
        "password=hunter22",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N",
        "token: 9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c",
        "aZ3kP9qL2mX7vB4nR8tY1wE6",
    ]:
        assert tf.is_sensitive(s), s
    for s in [
        "diffusion policy",
        "Model Predictive Control",
        "AbstractSingletonProxyFactoryBean",
        "Run `pip install -r requirements.txt` to install dependencies.",
        "https://docs.anthropic.com/en/docs/claude-code",
    ]:
        assert not tf.is_sensitive(s), s


def test_truncate():
    p = tf.prepare("a" * 600)
    assert p.truncated and len(p.text) == 500 and p.original_len == 600
    assert not tf.prepare("short").truncated


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
