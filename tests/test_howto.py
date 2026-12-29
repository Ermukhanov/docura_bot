import asyncio, types
from unittest.mock import AsyncMock, patch

from handlers import howto


def test_button_only_when_file_exists(tmp_path):
    with patch.object(howto, "VIDEO_DIR", str(tmp_path)):
        assert howto.video_row("ru") == []
        (tmp_path / "howto_kz.mp4").write_bytes(b"x")
        assert howto.video_row("kz")[0][0].callback_data == "howto_video" and howto.video_row("ru") == []


def test_second_send_reuses_file_id(tmp_path):
    (tmp_path / "howto_ru.mp4").write_bytes(b"x")
    msg = types.SimpleNamespace(reply_video=AsyncMock(return_value=types.SimpleNamespace(video=types.SimpleNamespace(file_id="F1"))), reply_text=AsyncMock())
    upd = types.SimpleNamespace(callback_query=None, effective_user=types.SimpleNamespace(id=1), effective_message=msg)
    h = howto.HowtoHandler(types.SimpleNamespace(get_user=AsyncMock(return_value={"lang": "ru"})))
    ctx = types.SimpleNamespace(bot_data={})
    with patch.object(howto, "VIDEO_DIR", str(tmp_path)):
        asyncio.run(h.send(upd, ctx)); asyncio.run(h.send(upd, ctx))
    assert msg.reply_video.await_args_list[1].args[0] == "F1"
