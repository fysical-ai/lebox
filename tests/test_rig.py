"""The rig file: the hardware written down once."""

import pytest

from lebox.rig import RigError, load_rig, rig_path

GOOD = """
follower: {type: so101_follower, port: /dev/serial/by-id/usb-A, id: follower}
leader:   {type: so101_leader,   port: /dev/serial/by-id/usb-B, id: leader}
box:      {port: /dev/serial/by-id/usb-C}
cameras:
  front: {type: opencv, index_or_path: /dev/video4, width: 640, height: 480, fps: 30}
hub_user: fysical
"""


def test_a_rig_file_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv("LEBOX_HOME", str(tmp_path))
    assert rig_path() == tmp_path / "rig.yaml"
    rig_path().write_text(GOOD)
    rig = load_rig()
    assert rig.follower == {"type": "so101_follower", "port": "/dev/serial/by-id/usb-A", "id": "follower"}
    assert rig.leader["id"] == "leader" and rig.box_port == "/dev/serial/by-id/usb-C" and rig.board_id == "box"
    assert rig.hub_user == "fysical"
    assert rig.cameras_flag == "{ front: {type: opencv, index_or_path: /dev/video4, width: 640, height: 480, fps: 30} }"


def test_a_rig_file_that_is_missing_or_incomplete_says_what_to_do(tmp_path):
    with pytest.raises(RigError, match="no rig file at"):
        load_rig(tmp_path / "rig.yaml")
    path = tmp_path / "rig.yaml"
    path.write_text(GOOD.replace("id: leader", ""))
    with pytest.raises(RigError, match="'leader' needs a type, a port and an id"):
        load_rig(path)
    path.write_text(GOOD.replace("box:      {port: /dev/serial/by-id/usb-C}", ""))
    with pytest.raises(RigError, match="'box' needs the port of the LeBox servo adapter"):
        load_rig(path)
    path.write_text(GOOD.replace("usb-C", "usb-A"))
    with pytest.raises(RigError, match="each have their own port"):
        load_rig(path)
    path.write_text("follower: [")
    with pytest.raises(RigError, match="not valid YAML"):
        load_rig(path)
    # Cameras and the hub user are optional.
    path.write_text(
        "\n".join(
            line
            for line in GOOD.splitlines()
            if "front" not in line and "cameras" not in line and "hub_user" not in line
        )
    )
    rig = load_rig(path)
    assert rig.cameras == {} and rig.hub_user is None
