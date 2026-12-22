"""The optional part that lets Claude hear: a small speech engine and its models.

Nothing here is downloaded until the user agrees. Every file is pinned to one
version and checked against the fingerprint below before it is used. Once it
is installed, hearing works without a network connection.
"""

import hashlib
import json
import os
import platform
import shutil
import ssl
import sys
import sysconfig
import tarfile
import tempfile
import time
import urllib.request
import zipfile

from . import SLUG

VERSION = "2.0.4"
PYPI = "https://files.pythonhosted.org/packages/"
MODELS = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"

# sherpa-onnx (Apache 2.0), by Python version, system and processor.
ENGINE = {
    ("core", "linux-arm64"): (
        "5a/70/2f2e7e829a55e445dd63ab1833e4fdb7853f22eb35d165dff7175356ffec/sherpa_onnx_core-2.0.4-py3-none-manylinux2014_aarch64.whl",
        "a3660eb06de68740740877fc9362ef871f2ea37f9bc4b9daf1b6309f5ede54a0"),
    ("cp38", "linux-arm64"): (
        "23/90/93f1c0e9879ca2bf66fcf382aa27d12b0a1e81c4842cf5afd61fc93db5ba/sherpa_onnx-2.0.4-cp38-cp38-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "a28271dbdb70d05e4b0e6d4595ae1a19a601665df85e1c9765e6674e90d9cf55"),
    ("cp39", "linux-arm64"): (
        "bf/02/dc05cce99d742f19f3674b6f254866330c6bf36c4efab15600fe52a47cb8/sherpa_onnx-2.0.4-cp39-cp39-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "1b4cf1cecd4b6f48437dd6a8075095952a5c6a94bd48d47b04da6a039f772dbf"),
    ("cp310", "linux-arm64"): (
        "f4/c6/318f433462ab3a8a52e8ce057dfb253c1b96cf98a338fae39b9095f7e719/sherpa_onnx-2.0.4-cp310-cp310-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "632fd9867cc35c6fe2541574659b0377313769f0db1804286491b4501c55a36e"),
    ("cp311", "linux-arm64"): (
        "82/3c/9159e0be20f0a1e0ab1f08e8150539cc2c73320f2adc6f1213a528f2bc05/sherpa_onnx-2.0.4-cp311-cp311-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "54bc9210a9b0c2a9d5aae54c2e5bccd0459709ecb2aae71c76bcf9f62b8733ff"),
    ("cp312", "linux-arm64"): (
        "82/a6/d17b2b4eb2ba6dfdd9c085147488366b7f32f746bbec06136d5d4dc84c6d/sherpa_onnx-2.0.4-cp312-cp312-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "8ec2a24f41c9a7d2f0d46ceb063d2d79e001bd395b1268f748b47f3bafa1589a"),
    ("cp313", "linux-arm64"): (
        "1d/98/85fec18177d519e7a78f5dfea45455334785c65a99017c4231559c0aaac4/sherpa_onnx-2.0.4-cp313-cp313-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "e6d37cbc0c68f944e22dd920b26dcabf7a83c395ed05d99165c06ab8c1fc83e8"),
    ("cp314", "linux-arm64"): (
        "3b/17/1c59e757a2362b853b1fd1e320b46d164e0ba636feb59476b08c561d7993/sherpa_onnx-2.0.4-cp314-cp314-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "4b624339ed3d98a72b76625d4dfde0743b191812e581227bbafb3301e6afad2a"),
    ("cp315", "linux-arm64"): (
        "28/7c/13487dcba59641fd4eae6de788370a5e3de62722c54f2c35c8ee8038831f/sherpa_onnx-2.0.4-cp315-cp315-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "3a9d8d0beb9a38f93e785928a5a94564fc368cc20be41696e0bc556b730cda53"),
    ("core", "linux-x86_64"): (
        "eb/49/72fc824414b42d3f0729f9b6ed7f43c1c506b085b0f927f6217ebcbe6c02/sherpa_onnx_core-2.0.4-py3-none-manylinux2014_x86_64.whl",
        "085a997fd0d12f1b0dcc98c72dfeed8127be31d88399fb28122c524cb4585698"),
    ("cp38", "linux-x86_64"): (
        "b9/43/02fc33369573f4da520504bb9a0105e31689f7fc499de010a82097a4fb78/sherpa_onnx-2.0.4-cp38-cp38-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "5b0b7c802e58ca798e5e807a7f74c602160741bbfa21bc49c5604227bd0bcf0c"),
    ("cp39", "linux-x86_64"): (
        "65/0d/87fb2a8d5b0f4d8f1ad393dd89c7282486a25746782289fa253639fad8ae/sherpa_onnx-2.0.4-cp39-cp39-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "c84bc7c6262f98f033208d579d45a067971a5ff4ba058238644c37827c290687"),
    ("cp310", "linux-x86_64"): (
        "5a/8a/8fc9903935f7f81c0a70e5b44a360337089e52dc29d056f4f7875584aa91/sherpa_onnx-2.0.4-cp310-cp310-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "d0616a24687c14d0e0edeb8345f16744065b6f5aa5cd5ddbb6c09ccf19e51177"),
    ("cp311", "linux-x86_64"): (
        "37/b6/b22d8b0b457a78ba7c9153c02a4bbee000b7d719b128e0e8836fbaddef81/sherpa_onnx-2.0.4-cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "7f7c2a8ba13506d3a0ac149939b5da541857c165d5df0c501db80d997df96a0f"),
    ("cp312", "linux-x86_64"): (
        "43/73/eb35466015d61ef29a1e6f5c10fdc7ebf151108101e58e9082a5243d8f2c/sherpa_onnx-2.0.4-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "7b36dccf08068325026bd5424213c531620a2439b0e3486d8846e21a024d7210"),
    ("cp313", "linux-x86_64"): (
        "6a/ca/f4ddeaa7ac802ff2097fa5535149ece68765334f6dc707d8e6373fe7a36e/sherpa_onnx-2.0.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "95bdde099e4dceb73d8579ee4a3840d0493522434345b80408f12cd1e2137079"),
    ("cp314", "linux-x86_64"): (
        "d1/44/58b27ae47779c51bc4a4b530f8cfa4971dced655ebd5457fb15d9ec00df7/sherpa_onnx-2.0.4-cp314-cp314-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "2995513aec4686ff2f47b50550a08455120543bf7093abdf69c0dc2aa13da901"),
    ("cp315", "linux-x86_64"): (
        "bd/ff/b7ad27526c2172b0a062fa463443c6e9f756de45ac2f10486863a223e44c/sherpa_onnx-2.0.4-cp315-cp315-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "2db83d51ffa329c96d5d8bfafcb75b8a09ad6867dc106f33c43198b2a9460d0b"),
    ("core", "mac-arm64"): (
        "23/9b/28d6b76762ced68a3f90328b14117edece2e833f276526b4ef24a1d1197e/sherpa_onnx_core-2.0.4-py3-none-macosx_11_0_arm64.whl",
        "e5ee190b0ec1ffb00b8bacb1b4b3aed1ad6ae4d4d16b9a4f245244cfe9c18e4a"),
    ("cp38", "mac-arm64"): (
        "71/ba/85030855db728e028064c2b2d02dfe07adf76cfecae06532c3d07bd524b8/sherpa_onnx-2.0.4-cp38-cp38-macosx_11_0_arm64.whl",
        "736ac66fa0b9fd01938fe0c1290261140278911e8d0eb6eed6375d8881e0cae8"),
    ("cp39", "mac-arm64"): (
        "0b/e0/3d76e7aa9ee0a3d4385c3d6bd4bf04f608bc4ab94151a2ec4319e5686ca2/sherpa_onnx-2.0.4-cp39-cp39-macosx_11_0_arm64.whl",
        "a180d0756a343809ac186a0621c73ede60f0eab8dc33a79032297d5e54c22733"),
    ("cp310", "mac-arm64"): (
        "08/d9/d7e32618e5951fd16aa4081a798fda74a01caee611117be9c8b75ede6bdf/sherpa_onnx-2.0.4-cp310-cp310-macosx_11_0_arm64.whl",
        "a25956bc6b922a8a1e9d4a4efb257af173eadbc53640a2fdd782df4c826724f0"),
    ("cp311", "mac-arm64"): (
        "3d/41/9c4ec3996325621cb389978627edd01c82bba6a2b5cf2b9fbc4cfa954878/sherpa_onnx-2.0.4-cp311-cp311-macosx_11_0_arm64.whl",
        "4b6715f0e7ba7af53173d58437d3168ce2d46db15d7b2a06597829f10df1a07b"),
    ("cp312", "mac-arm64"): (
        "8b/15/cc0ea242b00b5f7bb1106e513a561f7ebf4c5c7970b8fe6ff7cd6aa9aa62/sherpa_onnx-2.0.4-cp312-cp312-macosx_11_0_arm64.whl",
        "78749e5e696ab34ba624890faa74c675f5d665aab4c74cc9f0edd0d17d8185f4"),
    ("cp313", "mac-arm64"): (
        "37/65/86a158fb7f9b1b5722d9cc74b88b78a48eaa882c2c2ae8071d71120627a0/sherpa_onnx-2.0.4-cp313-cp313-macosx_11_0_arm64.whl",
        "64f2aec8f62cc26ce3c70575325e87fe1ecbfc17d83ba07c3eaa426b7364e812"),
    ("cp314", "mac-arm64"): (
        "b2/6e/d8929d9f07dab8846f7e3a7f16daf2b1a9423256dffd8f538abf2268883c/sherpa_onnx-2.0.4-cp314-cp314-macosx_11_0_arm64.whl",
        "f3dec490de335c4d6003f3d9891339577147338c693d63d2854d4304f0bf9b77"),
    ("cp315", "mac-arm64"): (
        "63/85/29668a3e2174300ca00ef907431f74af4dcddec2d3ba24ae1583246a3780/sherpa_onnx-2.0.4-cp315-cp315-macosx_11_0_arm64.whl",
        "52953a1e25a34b4e3d42f0502c5c001bfc3b135923d2c14d99846dfdea22fef6"),
    ("core", "mac-x86_64"): (
        "45/a3/2f56430a1ee89285ff7777d340a1ea243cec3344e72d2c57b8987477fdb2/sherpa_onnx_core-2.0.4-py3-none-macosx_10_15_x86_64.whl",
        "aa987e6d3bc75b09608cb15b77d6310f5ca68e20c0ed0fd47cf973b1b3f852ca"),
    ("cp38", "mac-x86_64"): (
        "17/20/b1827cc218e8cd8cf25507994e889d34af92a7354c48a0871406fdec9fb9/sherpa_onnx-2.0.4-cp38-cp38-macosx_10_15_x86_64.whl",
        "31ae01c580b271e9b2478d7c35f3c978d5db115b37b0c55260b9f7a4123369d3"),
    ("cp39", "mac-x86_64"): (
        "14/77/b0a2242f3a1097f3095c3d0dc01b39a28ccc081c85a6c6cc0b8592247dfb/sherpa_onnx-2.0.4-cp39-cp39-macosx_10_15_x86_64.whl",
        "cb2044f27a2128060ab5c0f1d3e35122f1b34ca615b5daf4752356fb4de4c93c"),
    ("cp310", "mac-x86_64"): (
        "98/94/822a6566c33ed245a3e15b63d64656cdb0844cb92c990c5fb3031d26c952/sherpa_onnx-2.0.4-cp310-cp310-macosx_10_15_x86_64.whl",
        "705712ee231f4c6493b628f8f07fe4df1875656869ff208f19101ee84a7c4faf"),
    ("cp311", "mac-x86_64"): (
        "c2/f3/5438113eba3cf41391aa7a036251c540777f0583948caa22034188e96c20/sherpa_onnx-2.0.4-cp311-cp311-macosx_10_15_x86_64.whl",
        "0675d89dd054fedfb25a6a2a6e96c937f240351b5e5a084d65f82c76e8d38bc3"),
    ("cp312", "mac-x86_64"): (
        "ea/bc/db78d24df15d6115af2411db17e2d01bd6fb792203c23388c723e91c7887/sherpa_onnx-2.0.4-cp312-cp312-macosx_10_15_x86_64.whl",
        "dbb49c69ee015104d1369d0a420e0b67d3b62b8ce450ac796f48af7f3662216f"),
    ("cp313", "mac-x86_64"): (
        "bf/a3/14e160ce7be68f55d1c308393dea04832ebf97e506686e96be4351010537/sherpa_onnx-2.0.4-cp313-cp313-macosx_10_15_x86_64.whl",
        "641a86769ebc0dfd21618952ed4e4d1688f37ea4aa786f8195cab17759d37d9c"),
    ("cp314", "mac-x86_64"): (
        "da/d2/f572ad7dd00079c568e955332448093c2ccd37976151b288859435dddfb1/sherpa_onnx-2.0.4-cp314-cp314-macosx_10_15_x86_64.whl",
        "97363e111997c84ee9f36617040794d4833fc3b46956f84787b0549deeb5c768"),
    ("cp315", "mac-x86_64"): (
        "fb/cc/553b844c914dd9b087fa7adaa7517428a26360febab07ced67cde42fde8a/sherpa_onnx-2.0.4-cp315-cp315-macosx_10_15_x86_64.whl",
        "6703946f9ef9bd3307e342f2931a6a4be146f668b7a9278df35ca4bc4e27e056"),
    ("core", "win-arm64"): (
        "3c/de/545af9003993f8e0ba6b282c35dfe3c239e9527a8641ee48c0a28ac8da17/sherpa_onnx_core-2.0.4-py3-none-win_arm64.whl",
        "426811f4dccde002b962a422e4baa77e17f4089f3eac018621fc0d8701244d43"),
    ("cp311", "win-arm64"): (
        "c1/3b/48bc40e56dea5b1043d0f7f9eb1f88ddd600a23bb408e4c60e7e4f5d1f49/sherpa_onnx-2.0.4-cp311-cp311-win_arm64.whl",
        "99577bfe9c67b835aaf006a62531853c9ad67e7f108a31ed18328d66a1071023"),
    ("cp312", "win-arm64"): (
        "c7/d6/6580e44191ddd6198f6f29878aa97bc9b89abcb0c00b96a29a2d1883ebe2/sherpa_onnx-2.0.4-cp312-cp312-win_arm64.whl",
        "1c2f2aaeff6be4c3b52d070a7a15bab5f7bf54ba66c5a0bce82cca4273d42bf4"),
    ("cp313", "win-arm64"): (
        "78/21/b6e02027f6a49ee2146b0a66b19b2582de61c26fef415f7c25a7d879f461/sherpa_onnx-2.0.4-cp313-cp313-win_arm64.whl",
        "499e4525747e6f60ad626f8283cd73b14126d4f270a8c9e6dcfbb33d11e5ced1"),
    ("cp314", "win-arm64"): (
        "9c/0f/363f59011c91427e8d8bb7746eaf4b2b40ccc7f073e964ab2aee911036bb/sherpa_onnx-2.0.4-cp314-cp314-win_arm64.whl",
        "17b50f4ca8d658812b90a5344cf3ab367e9d1a42126a4f9a4d7318710aa76023"),
    ("cp315", "win-arm64"): (
        "13/7d/5aaf748322c06fa63b28af719c608a8a42ba97539d9584220506deb6e108/sherpa_onnx-2.0.4-cp315-cp315-win_arm64.whl",
        "24f9b3f8828629750fc87169cebb337b8dd09bf0190f186bba049523cd9da924"),
    ("core", "win-x86_64"): (
        "17/1c/c257f40d17c228c627961f7d65fbb2aa4397c7393cb6779b99eeb32f9947/sherpa_onnx_core-2.0.4-py3-none-win_amd64.whl",
        "c4ae7a06bedc35b52f1278c2dbddd5d33758ae0573a11357bcf87577c8502574"),
    ("cp38", "win-x86_64"): (
        "20/3a/55c3113e7afd59c483f360e685b5ca121f2b5e32571c1789ab717aedba21/sherpa_onnx-2.0.4-cp38-cp38-win_amd64.whl",
        "1c2d664c4cc54d95f2c00ec574e16ebf6f2d39fa88ebbdfa667e5fa128df2741"),
    ("cp39", "win-x86_64"): (
        "0d/b0/f41f50455d4ce118e1d3c3f99b56b482e200a96c41b00e6c4eb88c3c1424/sherpa_onnx-2.0.4-cp39-cp39-win_amd64.whl",
        "0ddd6b144bdab5d1c3f0ac4637ceaf4bbf76d934b5dbc45d7803a336254143c1"),
    ("cp310", "win-x86_64"): (
        "5b/75/5e7bd49988d4829435eb6c36ea06e824a9724cc440d6542807e76dc0fc1e/sherpa_onnx-2.0.4-cp310-cp310-win_amd64.whl",
        "31ec191f6ef8a44005a98dff8cbfab2868f66a453a84c1ef0fd68f49a9c8b30e"),
    ("cp311", "win-x86_64"): (
        "56/58/fec046a5446aa34c358ee0046a26b5abe8759d714d3fa43446037c31924b/sherpa_onnx-2.0.4-cp311-cp311-win_amd64.whl",
        "1c2299520ce51c73f6e3a3911837645dd43fd66cb2e13dbb2d4e4f90248861f4"),
    ("cp312", "win-x86_64"): (
        "3a/a0/496e2d83b04c884fe992bcccce93fc586b11769de85df724111fac96cfec/sherpa_onnx-2.0.4-cp312-cp312-win_amd64.whl",
        "ede4c032ce527c953138c226e91228ed987c790987b7ac8c11b37da37ef66779"),
    ("cp313", "win-x86_64"): (
        "2a/75/c07ceae87b318f2dd462fb43914a4311ec2b050897a3708b603a390b724e/sherpa_onnx-2.0.4-cp313-cp313-win_amd64.whl",
        "b2ebde323122c5fc999fc12c86c928366345821b919055b6b46e5d172fea17c8"),
    ("cp314", "win-x86_64"): (
        "f1/4c/fe3f65b1b81153c3d986c2216cb30830baa1a1ba23546282e54937b5f57b/sherpa_onnx-2.0.4-cp314-cp314-win_amd64.whl",
        "750c9ebaddfb3de27e27dd78385d8a0dea9f8c333f4678e8aa05f959150983f5"),
    ("cp315", "win-x86_64"): (
        "d6/db/1723d83d0c4884fd76412e4cea05137f0ed0169f5d6952e54f2cb29ee891/sherpa_onnx-2.0.4-cp315-cp315-win_amd64.whl",
        "94c736abfe28d33497916e24a3dc8695b053a0b7a285cfd704c2d9ec60e72f85"),
}

# Models, and the only files kept from each.
PARTS = {
    "voice": (
        "asr-models/silero_vad.onnx",
        "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6", None),
    "sounds": (
        "audio-tagging-models/sherpa-onnx-ced-tiny-audio-tagging-2024-04-19.tar.bz2",
        "84baf315b57d61aa69480c4fee878dab54cbc7be3e877db334e65d8b087e23c3",
        ("model.int8.onnx", "class_labels_indices.csv")),
    "speakers": (           # WeSpeaker CAM++, to tell voices apart
        "speaker-recongition-models/wespeaker_en_voxceleb_CAM++.onnx",
        "00eddc01af58afef93d870df1138e41711619b4b7c1c505b48106ee003daa833", None),
    "european": (           # NVIDIA Parakeet TDT 0.6B v3, CC BY 4.0
        "asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2",
        "a2bc508667e1016024d4a335627c1f3d866a0b9e70a2279fed299b18e756e3d1",
        ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")),
}
MB = {"voice": 1, "sounds": 19, "speakers": 29, "european": 488}
EVERYONE = ("voice", "sounds", "speakers")
BUILT_IN = "european"       # its folder. English, and 24 other European languages


class HearingError(Exception):
    """Something the user can act on."""


def folder():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.normpath(os.path.join(base, SLUG, "hearing"))


def _machine():
    """The system and the processor this Python was made for, such as linux-x86_64."""
    name = platform.machine().lower()
    if sys.platform == "win32":         # a Python for one kind of processor can run on another
        name = sysconfig.get_platform().replace("win-", "")
        system = "win"
    elif sys.platform == "darwin":
        system = "mac"
    else:
        system = "linux" if platform.libc_ver()[0] == "glibc" else "linux without glibc"
    return f"{system}-{({'amd64': 'x86_64', 'aarch64': 'arm64'}).get(name, name)}"


def _abi():
    return f"cp{sys.version_info[0]}{sys.version_info[1]}"


def _engine_dir():
    return os.path.join(folder(), f"engine-{VERSION}-{_abi()}")


def part(name, file=""):
    return os.path.join(folder(), name, file) if file else os.path.join(folder(), name)


def files(model):
    """What is in the folder of a speech model: the paths by role, or {} if it is none we can run.

    Roles are those of the sherpa-onnx releases: encoder, decoder, joiner, tokens and model."""
    try:
        names = sorted(os.listdir(model), key=lambda n: ("int8" not in n, n))      # the smaller, faster one first
    except OSError:
        return {}
    out = {}
    for role in ("encoder", "decoder", "joiner", "model"):
        found = [n for n in names if n.endswith(".onnx") and role in n]
        if found:
            out[role] = os.path.join(model, found[0])
    tokens = [n for n in names if n.endswith("tokens.txt")]
    if not tokens or not (kind(out) and out):
        return {}
    return dict(out, tokens=os.path.join(model, tokens[0]))


def kind(found):
    """transducer, whisper or ctc, by the files a model has."""
    if "encoder" in found and "decoder" in found:
        return "transducer" if "joiner" in found else "whisper"
    return "ctc" if "model" in found else None


def own():
    """The folder of the user's own speech model, or None for the built-in one."""
    from . import settings
    chosen = settings.load()["speech"]
    return None if chosen == "default" else chosen


def _needed():
    return EVERYONE if own() else EVERYONE + (BUILT_IN,)


def missing():
    """What is not there yet."""
    out = [] if os.path.isdir(_engine_dir()) else ["engine"]
    return out + [name for name in _needed() if not os.path.isdir(part(name))]


def megabytes():
    engine = {"win": 21, "mac": 15}.get(_machine().split("-")[0], 27)
    return sum(engine if name == "engine" else MB[name] for name in missing())


def can_tell_voices():
    return os.path.isdir(part("speakers"))


def ready():
    """Can Claude hear right now, with this Python?"""
    return all(os.path.isdir(p) for p in (_engine_dir(), part("voice"), part("sounds"), own() or part(BUILT_IN)))


def python():
    """The Python that installed the engine, if it is still there."""
    try:
        with open(os.path.join(folder(), "python"), encoding="utf-8") as file:
            path = file.read().strip()
    except OSError:
        return None
    return path if os.path.exists(path) else None


def engine():
    """Import the speech engine from our own folder."""
    sys.path.insert(0, _engine_dir())
    import sherpa_onnx
    return sherpa_onnx


def offered():
    """True if the user has been offered hearing before. Remembers that they now have."""
    path = os.path.join(os.path.dirname(folder()), "offered")
    if os.path.exists(path):
        return True
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w"):
            pass
    except OSError:
        pass
    return False


def _trust():
    """Whom to trust for downloads. Python for Mac from python.org comes without any list, so use the system's."""
    context = ssl.create_default_context()
    if sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"]:
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


def _fetch(url, digest, to, progress=lambda done: None):
    """Download to a file and check its fingerprint."""
    seen = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60, context=_trust()) as reply, open(to, "wb") as out:
            while True:
                block = reply.read(1 << 20)
                if not block:
                    break
                seen.update(block)
                out.write(block)
                progress(len(block))
    except OSError as error:
        raise HearingError(f"The download from {url.split('/')[2]} failed ({error}).") from error
    if seen.hexdigest() != digest:
        raise HearingError(f"{os.path.basename(url)} is not the file this plugin expects, so it was thrown away.")


def _unpack(archive, wanted, to):
    """Copy only the wanted files out, by name, ignoring paths in the archive."""
    os.mkdir(to)
    left = set(wanted)
    with tarfile.open(archive, "r|bz2") as tar:
        for member in tar:
            name = os.path.basename(member.name)
            if member.isfile() and name in left and member.name.count("/") == 1:
                with open(os.path.join(to, name), "wb") as out:
                    shutil.copyfileobj(tar.extractfile(member), out)
                left.discard(name)
                if not left:
                    return
    raise HearingError(f"The download is missing {', '.join(sorted(left))}.")


def _put(source, name):
    """Move a finished folder into place in one step."""
    target = os.path.join(folder(), name)
    shutil.rmtree(target, ignore_errors=True)
    os.replace(source, target)


def install(say=print, progress=lambda percent: None):
    """Fetch whatever is missing. Safe to run again after a failure."""
    done, total = [0, -1], max(1, megabytes())

    def count(size):
        done[0] += size
        percent = min(99, done[0] // (total * 10000))
        if percent != done[1]:
            done[1] = percent
            progress(percent)
    here = _machine()
    wheels = [ENGINE.get((abi, here)) for abi in ("core", _abi())]
    if not all(wheels):
        raise HearingError(f"There is no speech engine for Python {platform.python_version()} on {here}. "
                           "Watching without sound still works.")
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    for name in os.listdir(folder()):       # left by a download that was cut off, by a crash for example
        old = os.path.join(folder(), name)
        if name.startswith("new-") and time.time() - os.path.getmtime(old) > 86400:
            shutil.rmtree(old, ignore_errors=True)
    with tempfile.TemporaryDirectory(dir=folder(), prefix="new-") as work:
        if not os.path.isdir(_engine_dir()):
            say("Getting the speech engine...")
            made = os.path.join(work, "engine")
            for number, (path, digest) in enumerate(wheels):
                file = os.path.join(work, f"{number}.whl")
                _fetch(PYPI + path, digest, file, count)
                with zipfile.ZipFile(file) as wheel:
                    wheel.extractall(made)
            _put(made, os.path.basename(_engine_dir()))
        for name in _needed():
            if os.path.isdir(part(name)):
                continue
            say(f"Getting the {'speech' if name == BUILT_IN else name} model...")
            made, file = os.path.join(work, name), os.path.join(work, "download")
            path, digest, wanted = PARTS[name]
            _fetch(MODELS + path, digest, file, count)
            if wanted:
                _unpack(file, wanted, made)
            else:
                os.mkdir(made)
                os.replace(file, os.path.join(made, os.path.basename(path)))
            _put(made, name)
    with open(os.path.join(folder(), "python"), "w", encoding="utf-8") as file:
        file.write(sys.executable)


def remove():
    found = os.path.isdir(folder())
    shutil.rmtree(folder(), ignore_errors=True)
    return found


def report(kind, **data):
    """One line of JSON from the listening process to the watcher."""
    sys.stdout.write(json.dumps(dict(data, kind=kind)) + "\n")     # in one piece, as several threads report
    sys.stdout.flush()
