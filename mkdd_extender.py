#!/usr/bin/env python3
"""
MKDD Extender is a tool that extends Mario Kart: Double Dash!! with 144 extra custom race tracks and
54 extra custom battle stages.
"""

import argparse
import collections
import configparser
import contextlib
import difflib
import hashlib
import itertools
import json
import logging
import math
import os
import pathlib
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import textwrap
import time
import traceback
import warnings
import wave
import zipfile
from collections.abc import Callable, Generator
from typing import Any

from PIL import Image, ImageDraw, ImageFont

import ast_converter
import code_patcher
import rarc
from tools import bti, gcm
from tools.gc_c_kit import dolreader
from tools.GeckoLoader import GeckoLoader

with warnings.catch_warnings():
    warnings.filterwarnings('ignore', category=DeprecationWarning)
    import audioop  # Deprecated in Python 3.11.

__version__ = '2.16.0'

LANGUAGES = ('English', 'French', 'German', 'Italian', 'Japanese', 'Spanish')
"""
List of all the known languages in the three regions.
"""

COURSES = (
    'Luigi',
    'Peach',
    'BabyLuigi',
    'Desert',
    'Nokonoko',
    'Mario',
    'Daisy',
    'Waluigi',
    'Snow',
    'Patapata',
    'Yoshi',
    'Donkey',
    'Wario',
    'Diddy',
    'Koopa',
    'Rainbow',
    'Mini7',
    'Mini2',
    'Mini3',
    'Mini8',
    'Mini1',
    'Mini5',
)
"""
Internal names of the courses, in order of appearance.
"""

COURSE_TO_NAME = {
    'BabyLuigi': 'Baby Park',
    'Koopa': "Bowser's Castle",
    'Daisy': 'Daisy Cruiser',
    'Diddy': 'Dino Dino Jungle',
    'Donkey': 'DK Mountain',
    'Desert': 'Dry Dry Desert',
    'Nokonoko': 'Mushroom Bridge',
    'Patapata': 'Mushroom City',
    'Luigi': 'Luigi Circuit',
    'Mario': 'Mario Circuit',
    'Peach': 'Peach Beach',
    'Rainbow': 'Rainbow Road',
    'Snow': 'Sherbet Land',
    'Waluigi': 'Waluigi Stadium',
    'Wario': 'Wario Colosseum',
    'Yoshi': 'Yoshi Circuit',
    'Mini7': 'Cookie Land',
    'Mini2': 'Nintendo GameCube',
    'Mini3': 'Block City',
    'Mini8': 'Pipe Plaza',
    'Mini1': "Luigi's Mansion",
    'Mini5': 'Tilt-A-Kart',
}
"""
Map from the course internal name to the course natural name.
"""

COURSE_TO_PREVIEW_IMAGE_NAME = {
    'BabyLuigi': 'baby_park',
    'Koopa': 'bowser_castle',
    'Daisy': 'daisy_ship',
    'Diddy': 'dino_dino_jungle',
    'Donkey': 'dk_mountain',
    'Desert': 'kara_kara_desert',
    'Nokonoko': 'kinoko_bridge',
    'Patapata': 'konoko_city',
    'Luigi': 'luigi_circuit',
    'Mario': 'mario_circuit',
    'Peach': 'peach_beach',
    'Rainbow': 'rainbow_road',
    'Snow': 'sherbet_land',
    'Waluigi': 'waluigi_stadium',
    'Wario': 'wario_colosseum',
    'Yoshi': 'yoshi_circuit',
    'Mini7': '1',
    'Mini2': '3',
    'Mini3': '2',
    'Mini8': '4',
    'Mini1': '6',
    'Mini5': '5',
}
"""
A dictionary to map the internal course name to the [partial] name of the preview images in the
`SceneData/<language>/courseselect.arc` archive, which is `cop_<partial_name>.bti`.

For battle stages, preview images are stored in the `SceneData/<language>/mapselect.arc` archive,
and the image name template is `battlemapsnap<partial_name>.bti`.
"""

COURSE_TO_LABEL_IMAGE_NAME = {**dict(COURSE_TO_PREVIEW_IMAGE_NAME), 'Patapata': 'kinoko_city'}
"""
A dictionary to map the internal course name to the [partial] name of the label images in the
`SceneData/<language>/courseselect.arc` archive, which is `coname_<partial_name>.bti`.

For battle stages, label images are stored in the `SceneData/<language>/mapselect.arc` archive,
and the image name template is `mozi_map<partial_name>.bti`.

This is identical to `COURSE_TO_PREVIEW_IMAGE_NAME`, except for the `Patapata` entry, which differs.
"""

EXTENDER_CUP_LABEL = {
    'English': 'Extender Cup',
    'French': 'Coupe Extender',
    'German': 'Extender-Cup',
    'Italian': 'Trofeo Extender',
    'Japanese': 'Extenderカップ',
    'Spanish': 'Copa Extender',
}
"""
Text that is used in the label image for the Extender Cup.
"""

EXTENDER_CUP_PREVIEW_TEXT = {
    'English': 'All the {} courses',
    'French': 'Tous les {} cours',
    'German': 'Alle {} Kurse',
    'Italian': 'Tutti i {} percorsi',
    'Japanese': '{}コース',
    'Spanish': 'Todos los {} circuitos',
}
"""
Text that is used in the preview image for the Extender Cup.
"""

MAX_EXTRA_PAGES = 9
"""
The maximum number of extra pages that can be added to the game, to a total of 10 pages, including
the first page that features the stock courses.
"""

MAX_PAGES = 1 + MAX_EXTRA_PAGES
"""
The maximum number of pages that can be present int the game.
"""

RACE_TRACK_COUNT = 16
"""
Total number of race tracks in the unmodified game.
"""

BATTLE_STAGE_COUNT = 6
"""
Total number of battle stages in the unmodified game.
"""

RACE_AND_BATTLE_COURSE_COUNT = RACE_TRACK_COUNT + BATTLE_STAGE_COUNT
"""
Sum of the total number of race tracks and battle stages in the unmodified game.
"""

PREFIXES = tuple(
    f'{chr(ord("A") + page_index)}{i + 1:02}'
    for page_index, i in itertools.product(range(MAX_EXTRA_PAGES), range(16))
)
"""
A list of the "prefixes" that are used when naming the course archives. First letter states the
page, and the next two digits indicate the course index in the page (from `01` to `16`, or from `01`
to `22` if battle stages are present).
"""

PREFIXES_WITH_BATTLE_STAGES = tuple(
    f'{chr(ord("A") + page_index)}{i + 1:02}'
    for page_index, i in itertools.product(
        range(MAX_EXTRA_PAGES),
        range(RACE_AND_BATTLE_COURSE_COUNT),
    )
)
"""
A list of the "prefixes" that are used when naming the track archives. First letter states the page,
and the next two digits indicate the track index in the page (from `01` to `16`, or from `01` to
`22` if battle stages are present).
"""

CUP_NAMES = ('Mushroom Cup', 'Flower Cup', 'Star Cup', 'Special Cup')
"""
English names of the four cups.
"""

MAX_ISO_SIZE = 1459978240
"""
The maximum size of the GameCube ISO files that GameCube or Wii can support.
"""

EXTREME_MAX_ISO_SIZE = 4 * 1024 * 1024 * 1024
"""
The maximum size that the GCM file format can support.
"""

PREVIEW_IMAGE_SIZE = 256, 184
"""
Resolution of the race tracks preview images.
"""

BATTLE_STAGES_PREVIEW_IMAGE_SIZE = 192, 136
"""
Resolution of the battle stages preview images.
"""

LABEL_IMAGE_SIZE = 256, 32
"""
Resolution of the course label images.
"""

linux = platform.system() == 'Linux'
windows = platform.system() == 'Windows'
macos = platform.system() == 'Darwin'

frozen = getattr(sys, 'frozen', False)


class _CustomFormatter(logging.Formatter):
    yellow = '\x1b[0;33m' if not windows else ''
    bold_red = '\x1b[1;91m' if not windows else ''
    bold_fucsia = '\x1b[1;95m' if not windows else ''
    reset = '\x1b[0m' if not windows else ''

    def __init__(self) -> None:
        super().__init__()

        fmt = '%(asctime)s %(levelname)-8s %(name)-15s %(message)s'
        self.__formatters = {
            logging.DEBUG: logging.Formatter(fmt),
            logging.INFO: logging.Formatter(fmt),
            logging.WARNING: logging.Formatter(self.yellow + fmt + self.reset),
            logging.ERROR: logging.Formatter(self.bold_red + fmt + self.reset),
            logging.CRITICAL: logging.Formatter(self.bold_fucsia + fmt + self.reset),
        }

    def format(self, record: logging.LogRecord) -> str:
        return self.__formatters[record.levelno].format(record)


class NoInternalModuleFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno > logging.WARNING or record.module not in ('rarc', 'ast_converter')


console_handler = logging.StreamHandler()
console_handler.setLevel(logging.DEBUG)
console_handler.setFormatter(_CustomFormatter())
console_handler.addFilter(NoInternalModuleFilter())

logging.basicConfig(datefmt='%Y-%m-%d %H:%M:%S', level=logging.INFO, handlers=(console_handler,))

log = logging.getLogger('mkdd-extender')

script_path = os.path.realpath(__file__)
script_dir = os.path.dirname(script_path)
tools_dir = os.path.join(script_dir, 'tools')
data_dir = os.path.join(script_dir, 'data')

TEMP_DIR_PREFIX = 'mkddext'

try:
    RESAMPLING_FILTER = Image.Resampling.LANCZOS
except AttributeError:
    # If the Pillow version is old, the enum class won't be available. Fall back to the deprecated
    # value for now.
    RESAMPLING_FILTER = Image.LANCZOS


class MKDDExtenderError(Exception):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

        self.text = None
        self.detailed_text = None


class MKDDExtenderCanceled(Exception):
    pass


if frozen:
    # The function that loads resource files in GeckoLoader will be monkey-patched to account for
    # the extra directory that PyInstaller introduces.
    def geckoloader_resource_path(relative_path: pathlib.Path) -> pathlib.Path:
        base_path = pathlib.Path(sys.executable).parent / '_internal'
        if not base_path.is_dir():
            msg = f'"{base_path}" not found or not a directory'
            raise MKDDExtenderError(msg)
        path = base_path / relative_path
        if not path.exists():
            msg = f'"{path}" not found'
            raise MKDDExtenderError(msg)
        return path

    GeckoLoader.resource_path = geckoloader_resource_path


@contextlib.contextmanager
def current_directory(dirpath: str) -> Generator[None, None, None]:
    cwd = os.getcwd()
    try:
        os.chdir(dirpath)
        yield
    finally:
        os.chdir(cwd)


def remove_file(filepath: str) -> None:
    with contextlib.suppress(Exception):
        os.remove(filepath)


def safe_copyfile(src_filepath: str, dst_filepath: str) -> None:
    if os.path.isfile(src_filepath):
        os.makedirs(os.path.dirname(dst_filepath), exist_ok=True)
        shutil.copyfile(src_filepath, dst_filepath)


def make_link(src_filepath: str, dst_filepath: str, attempt_copy_on_error: bool = True) -> None:
    remove_file(dst_filepath)
    try:
        os.link(src_filepath, dst_filepath)
    except OSError:
        if attempt_copy_on_error:
            shutil.copyfile(src_filepath, dst_filepath)
        else:
            raise


def rename(src_path: str, dst_path: str) -> None:
    if src_path == dst_path:
        return

    if windows and src_path.lower() == dst_path.lower():
        src_filename = os.path.basename(src_path)
        dst_filename = os.path.basename(dst_path)
        if src_filename != dst_filename:
            rename(src_path, f'{dst_path}_')
            rename(f'{dst_path}_', dst_path)
        return

    if os.path.exists(dst_path):
        msg = f'Rename "{src_path}" to "{dst_path}" failed: destination exists.'
        raise RuntimeError(msg)

    if windows and os.path.isdir(src_path) and shutil.which('robocopy'):
        with subprocess.Popen(
            ('robocopy', '/e', '/move', '/ndl', '/nfl', src_path, dst_path),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as process:
            process.communicate()
            success_code = 0 <= process.returncode <= 7  # https://ss64.com/nt/robocopy-exit.html
            if not success_code:
                msg = (
                    f'Rename "{src_path}" to "{dst_path}" failed: '
                    f'robocopy returned {process.returncode}.'
                )
                raise RuntimeError(msg)
    else:
        try:
            os.rename(src_path, dst_path)
        except Exception as e:
            error = str(e) or 'Unknown error'
            msg = f'Rename "{src_path}" to "{dst_path}" failed: {error}'
            raise RuntimeError(msg) from e


def clean_stale_temp_dirs() -> None:
    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        user_tmp_dir = os.path.dirname(tmp_dir)

    for name in os.listdir(user_tmp_dir):
        if name.startswith(TEMP_DIR_PREFIX):
            with contextlib.suppress(Exception):
                shutil.rmtree(os.path.join(user_tmp_dir, name))


def run(command: list, verbose: bool = False, cwd: str | None = None) -> int:
    creationflags = 0
    if windows:
        creationflags |= subprocess.CREATE_NO_WINDOW

    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        text=True,
        creationflags=creationflags,
    ) as process:
        output, errors = process.communicate()
        if output and (verbose or (process.returncode and not errors)):
            log.info(output)
        if errors:
            log.error(errors)
        return process.returncode


def md5sum(filepath: str) -> str:
    return hashlib.md5(open(filepath, 'rb').read()).hexdigest()


def stablehash(obj: object) -> int:
    if isinstance(obj, str):
        obj = hashlib.md5(obj.encode()).digest()
    if isinstance(obj, collections.abc.Iterable):
        obj = tuple(map(stablehash, obj))
    return hash(obj)


def build_file_list(dirpath: str) -> tuple[str]:

    def _build_file_list(dirpath: str) -> tuple[str]:
        result = []
        for name in sorted(os.listdir(dirpath) if dirpath else os.listdir()):
            path = os.path.normpath(os.path.join(dirpath, name))
            result.append(path)
            if os.path.isdir(path):
                result.extend(_build_file_list(path))
        return tuple(result)

    with current_directory(dirpath):
        return _build_file_list('')


def get_custom_track_name(path: str) -> str:

    def name_from_trackinfo(trackinfo_filepath: str) -> str:
        trackinfo = configparser.ConfigParser()
        try:
            trackinfo.read(trackinfo_filepath)
            name = trackinfo['Config']['trackname']
            name = name.strip().lstrip('🎈').strip()
            course = course_name_to_course(trackinfo['Config']['replaces'])
            is_battle_stage = course.startswith('Mini')
        except Exception:
            return ''
        else:
            return f'🎈 {name}' if is_battle_stage else name

    # If it's a directory, check if it contains the `trackinfo.ini` file. If it contains a single
    # directory, check also in that directory.
    if os.path.isdir(path):
        names = os.listdir(path)
        if 'trackinfo.ini' in names:
            return name_from_trackinfo(os.path.join(path, 'trackinfo.ini'))
        if len(names) == 1:
            return get_custom_track_name(os.path.join(path, names[0]))

    # If it's an archive, check if the `trackinfo.ini` file can be found in the entry list.
    elif path.endswith('.zip'):
        with zipfile.ZipFile(path, 'r') as f:
            names = f.namelist()

            trackinfo_entries = []
            for name in names:
                if os.path.basename(name) == 'trackinfo.ini':
                    trackinfo_entries.append(name)

            # Only accepted if there is a single entry.
            if len(trackinfo_entries) == 1:
                trackinfo_entry = trackinfo_entries[0]
                with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
                    f.extract(trackinfo_entry, tmp_dir)
                    f.close()

                    return name_from_trackinfo(os.path.join(tmp_dir, trackinfo_entry))

    return ''


def scan_custom_tracks_directory(dirpath: str) -> dict[str, str]:
    try:
        names = sorted(os.listdir(dirpath))
    except Exception:
        return None

    paths_to_track_name = {}
    for name in names:
        path = os.path.join(dirpath, name)

        if os.path.isdir(path) and not os.path.isfile(os.path.join(path, 'track.arc')):
            nested_paths_to_track_name = scan_custom_tracks_directory(path)
            if nested_paths_to_track_name:
                paths_to_track_name.update(nested_paths_to_track_name)
                continue

        try:
            track_name = get_custom_track_name(path)
            if track_name:
                paths_to_track_name[path] = track_name
                continue
        except Exception:
            pass

    return paths_to_track_name


def extract_and_flatten(src_path: str, dst_dirpath: str) -> None:
    # Extracts a ZIP archive into the given directory. If the archive contains a single directory,
    # it will be unwrapped. If the archive contains a nested archive, it will be extracted too.
    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        if os.path.isfile(src_path):
            shutil.unpack_archive(src_path, tmp_dir)
        else:
            shutil.copytree(src_path, os.path.join(tmp_dir, os.path.basename(src_path)))

        paths = tuple(os.path.join(tmp_dir, p) for p in os.listdir(tmp_dir))

        while len(paths) == 1:
            # If there is only one entry, and it's another archive, apply action recursively.
            path = paths[0]
            if path.endswith('.zip') and os.path.isfile(path):
                extract_and_flatten(path, dst_dirpath)
                return

            # If there is only one entry, and it's a directory, make it current.
            if os.path.isdir(path):
                paths = tuple(os.path.join(path, p) for p in os.listdir(path))
                continue

            break

        if paths:
            os.makedirs(dst_dirpath, exist_ok=True)
            for path in paths:
                shutil.move(path, dst_dirpath)


def unwrap_custom_track(dirpath: str) -> None:
    # With the assumption that a `trackinfo.ini` file exists in the given directory, or in a
    # subdirectory, ensure that the file remains reachable in the top-level directory.

    # Early out if file already present in the top-level directory.
    if os.path.isfile(os.path.join(dirpath, 'trackinfo.ini')):
        return

    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        nested_dirpath = None
        for rootpath, _dirnames, filenames in os.walk(dirpath):
            for filename in filenames:
                if filename == 'trackinfo.ini':
                    nested_dirpath = rootpath
                    break
            if nested_dirpath is not None:
                break

        if nested_dirpath is None:
            msg = f'Unable to locate `trackinfo.ini` in "{dirpath}".'
            raise MKDDExtenderError(msg)

        shutil.move(nested_dirpath, tmp_dir)
        shutil.rmtree(dirpath)
        shutil.move(os.path.join(tmp_dir, os.path.basename(nested_dirpath)), dirpath)


def course_name_to_course(course_name: str) -> str:
    # A distance between strings is used for the comparison, as there are some courses names that
    # are often used inaccurately (e.g. missing apostrophe in Bowser's Castle).
    courses_weight = [
        (course, difflib.SequenceMatcher(None, other_course_name, course_name).ratio())
        for course, other_course_name in COURSE_TO_NAME.items()
    ]
    return sorted(courses_weight, key=lambda e: e[1])[-1][0]


def rip_minimap_coordinates(
    iso_dirpath: str,
) -> tuple[list[list[tuple[float, float, float, float, int]]] | None, bool]:
    dol_path = os.path.join(iso_dirpath, 'sys', 'main.dol')

    initial_minimap_values = []
    initial_minimap_values_dict = code_patcher.read_minimap_values(
        get_game_id(iso_dirpath),
        dol_path,
    )
    for course in COURSES:
        initial_minimap_values.append(initial_minimap_values_dict[course])

    with open(dol_path, 'rb') as f:
        dol_data = f.read()

    luigi_coordinates = struct.pack('>ffff', *initial_minimap_values_dict['Luigi'][0:4])
    cookieland_coordinates = struct.pack('>ffff', *initial_minimap_values_dict['Mini7'][0:4])
    orientations = b''
    for _, _, _, _, orientation in initial_minimap_values:
        orientations += struct.pack('>B', orientation)

    offset = dol_data.find(luigi_coordinates)
    offset = dol_data.find(luigi_coordinates, offset + 1)

    is_extended_iso = offset != -1
    if not is_extended_iso:
        return [initial_minimap_values], False

    BYTE_COUNT = 16  # Size of '>ffff'.
    theoretical_cookieland_coordinates = dol_data[
        offset + RACE_TRACK_COUNT * BYTE_COUNT : offset + RACE_TRACK_COUNT * BYTE_COUNT + BYTE_COUNT
    ]
    has_battle_stages = cookieland_coordinates == theoretical_cookieland_coordinates

    if has_battle_stages:
        orientations_offset = dol_data.find(orientations)
    else:
        orientations_offset = dol_data.find(orientations[:RACE_TRACK_COUNT])

    assert orientations_offset > offset

    course_per_page = RACE_AND_BATTLE_COURSE_COUNT if has_battle_stages else RACE_TRACK_COUNT

    delta = orientations_offset - offset
    page_count = round(delta / course_per_page / BYTE_COUNT)

    minimap_values = []

    coordinates_data = dol_data[offset:]
    orientations_data = dol_data[orientations_offset:]

    for _ in range(page_count):
        page_minimap_values = []

        for _ in range(course_per_page):
            page_minimap_values.append(
                struct.unpack('>ffff', coordinates_data[0:BYTE_COUNT])
                + struct.unpack('>B', orientations_data[0:1]),
            )

            coordinates_data = coordinates_data[BYTE_COUNT:]
            orientations_data = orientations_data[1:]

        if not has_battle_stages:
            page_minimap_values.extend(initial_minimap_values[-BATTLE_STAGE_COUNT:])

        minimap_values.append(page_minimap_values)

    return minimap_values, has_battle_stages


def rip_audio_stream_filepaths(iso_dirpath: str, page_count: int) -> list[tuple[tuple[str, str]]]:
    dol_path = os.path.join(iso_dirpath, 'sys', 'main.dol')
    with open(dol_path, 'rb') as f:
        dol_data = f.read()

    initial_audio_data_list = gather_audio_file_indices(iso_dirpath, {}, {})[0]

    # The data may have been written as `char` or as `short`; try both.
    initial_audio_data = b''
    for value in initial_audio_data_list:
        initial_audio_data += struct.pack('>B', value)
    offset = dol_data.find(initial_audio_data)
    BYTE_COUNT = 1
    if offset == -1:
        initial_audio_data = b''
        for value in initial_audio_data_list:
            initial_audio_data += struct.pack('>H', value)
        offset = dol_data.find(initial_audio_data)
        BYTE_COUNT = 2

    assert page_count == 1 or offset != -1

    TABLE_FILE_INDEX_TO_COURSE_INDEX = {
        0: 2,  # Baby Park
        1: 1,  # Peach Beach
        2: 6,  # Daisy Cruiser
        3: 0,  # Luigi Circuit
        4: 5,  # Mario Circuit
        5: 10,  # Yoshi Circuit
        6: 4,  # Mushroom Bridge
        7: 9,  # Mushroom City
        8: 7,  # Waluigi Stadium
        9: 12,  # Wario Colosseum
        10: 13,  # Dino Dino Jungle
        11: 11,  # DK Mountain
        12: 14,  # Bowser's Castle
        13: 15,  # Rainbow Road
        14: 3,  # Dry Dry Desert
        15: 8,  # Sherbet Land
    }

    file_list = build_file_list(iso_dirpath)

    pages_audio_filepath_indexes = []
    for _ in range(page_count):
        page_audio_file_indexes = [[] for _ in range(RACE_TRACK_COUNT)]
        for i in range(32):
            if offset >= 0:
                audio_file_index = struct.unpack(
                    '>B' if BYTE_COUNT == 1 else '>H',
                    dol_data[offset : offset + BYTE_COUNT],
                )[0]
                offset += BYTE_COUNT
            else:
                audio_file_index = initial_audio_data_list[i]
            filepath = os.path.join(iso_dirpath, file_list[audio_file_index])
            page_audio_file_indexes[
                TABLE_FILE_INDEX_TO_COURSE_INDEX[i if i < 16 else i - 16]
            ].append(filepath)
        pages_audio_filepath_indexes.append(page_audio_file_indexes)

    return pages_audio_filepath_indexes


def rip_courses_from_iso(
    filepath: str,
    dirpath: str,
    humanreadable_formats: bool,
) -> tuple[int, int]:
    os.makedirs(dirpath, exist_ok=True)

    if os.listdir(dirpath):
        msg = f'Destination directory "{dirpath}" is not empty'
        raise MKDDExtenderError(msg)

    iso_tmp_dir = tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX)
    iso_tmp_dirpath = iso_tmp_dir.name

    gcm_file = gcm.GCM(filepath)
    try:
        gcm_file.read_entire_disc()
    except Exception as e:
        msg = f'Unable to read input ISO image: {e!s}'
        raise MKDDExtenderError(msg) from e
    tuple(gcm_file.export_disc_to_folder_with_changed_files(iso_tmp_dirpath))  # It's a generator.

    RARC_FILENAMES = ('coursename.arc', 'courseselect.arc', 'mapselect.arc')
    files_dirpath = os.path.join(iso_tmp_dirpath, 'files')
    scenedata_dirpath = os.path.join(files_dirpath, 'SceneData')
    scenedata_filenames = os.listdir(scenedata_dirpath)
    for language in LANGUAGES:
        if language not in scenedata_filenames:
            continue
        for filename in RARC_FILENAMES:
            filepath = os.path.join(scenedata_dirpath, language, filename)
            rarc.extract(filepath, os.path.dirname(filepath))

    minimap_values, has_extended_battle_stages = rip_minimap_coordinates(iso_tmp_dirpath)
    page_count = len(minimap_values) if minimap_values else 1

    audio_stream_filepaths = rip_audio_stream_filepaths(iso_tmp_dirpath, page_count)

    page_definitions = []
    for name in sorted(os.listdir(files_dirpath)):
        if name == 'Course':
            page_definitions.append(
                (
                    None,
                    'Course',
                    'CourseName',
                    'StaffGhosts',
                ),
            )
        else:
            COURSE_PATTERN = re.compile(r'^Cours(.)$')
            match = COURSE_PATTERN.match(name)
            if match is not None:
                index = match.group(1)
                page_definitions.append(
                    (
                        int(index, 16),
                        f'Cours{index}',
                        f'CourseNam{index}',
                        f'StaffGhost{index}',
                    ),
                )

    for i, (
        index,
        course_dirname,
        coursename_dirname,
        staffghost_dirname,
    ) in enumerate(page_definitions):
        course_dirpath = os.path.join(files_dirpath, course_dirname)
        coursename_dirpath = os.path.join(files_dirpath, coursename_dirname)
        staffghosts_dirpath = os.path.join(files_dirpath, staffghost_dirname)

        for j, course_name in enumerate(COURSES):
            is_battle_stage = 'Mini' in course_name

            # Only for the first page will battle stages be processed if this is not a extended
            # ISO that has extended the number of battle stages.
            if index not in (None, 0) and is_battle_stage and not has_extended_battle_stages:
                continue

            replaces_name = f'{COURSE_TO_NAME[course_name]}'
            course_type = 'Battle Stage' if is_battle_stage else 'Race Track'
            custom_course_name = f'Page {i + 1:02} - {course_type} {j + 1:02}'
            custom_course_dirpath = os.path.join(dirpath, custom_course_name)
            os.makedirs(custom_course_dirpath)

            # Info file.
            with open(
                os.path.join(custom_course_dirpath, 'trackinfo.ini'),
                'w',
                encoding='utf-8',
            ) as f:
                f.write(
                    '[Config]\n'
                    'author = Unknown\n'
                    f'trackname = {custom_course_name}\n'
                    f'replaces = {replaces_name}\n'
                    f'replaces_music = {replaces_name}\n'
                    'main_language = English\n',
                )

            # Minimap coordinates.
            if minimap_values is not None:
                coordinates = minimap_values[i][j]
                coordinates_dict = {
                    'Top Left Corner X': coordinates[0],
                    'Top Left Corner Z': coordinates[1],
                    'Bottom Right Corner X': coordinates[2],
                    'Bottom Right Corner Z': coordinates[3],
                    'Orientation': coordinates[4],
                }
                with open(
                    os.path.join(custom_course_dirpath, 'minimap.json'),
                    'w',
                    encoding='utf-8',
                ) as f:
                    f.write(json.dumps(coordinates_dict, indent=4))

            # Copy main RARC course files.
            if course_name == 'Luigi':
                safe_copyfile(
                    os.path.join(course_dirpath, f'{course_name}2.arc'),
                    os.path.join(custom_course_dirpath, 'track.arc'),
                )
                safe_copyfile(
                    os.path.join(course_dirpath, f'{course_name}2L.arc'),
                    os.path.join(custom_course_dirpath, 'track_mp.arc'),
                )
                safe_copyfile(
                    os.path.join(course_dirpath, f'{course_name}.arc'),
                    os.path.join(custom_course_dirpath, 'track_50cc.arc'),
                )
                safe_copyfile(
                    os.path.join(course_dirpath, f'{course_name}L.arc'),
                    os.path.join(custom_course_dirpath, 'track_mp_50cc.arc'),
                )
            else:
                safe_copyfile(
                    os.path.join(course_dirpath, f'{course_name}.arc'),
                    os.path.join(custom_course_dirpath, 'track.arc'),
                )
                safe_copyfile(
                    os.path.join(course_dirpath, f'{course_name}L.arc'),
                    os.path.join(custom_course_dirpath, 'track_mp.arc'),
                )

            # Staff ghost.
            if not is_battle_stage:
                safe_copyfile(
                    os.path.join(staffghosts_dirpath, f'{course_name}.ght'),
                    os.path.join(custom_course_dirpath, 'staffghost.ght'),
                )

            # Course images.
            if index is not None and (not is_battle_stage or has_extended_battle_stages):
                with_page_index_xfix_func = (
                    with_page_index_infix if is_battle_stage else with_page_index_suffix
                )
            else:

                def with_page_index_xfix_func(page_index: int, path: str) -> str:
                    del page_index
                    return path

            for language in LANGUAGES:
                course_images_dirpath = os.path.join(
                    custom_course_dirpath,
                    'course_images',
                    language,
                )
                safe_copyfile(
                    os.path.join(coursename_dirpath, language, f'{course_name}_name.bti'),
                    os.path.join(course_images_dirpath, 'track_big_logo.bti'),
                )
                if not is_battle_stage:
                    if index in (None, 0):
                        # Extender does not modify the small logo (used in **RECORDS** screen),
                        # so only take it for the first page.
                        safe_copyfile(
                            os.path.join(
                                scenedata_dirpath,
                                language,
                                'coursename',
                                'timg',
                                f'{course_name.lower()}_names.bti',
                            ),
                            os.path.join(course_images_dirpath, 'track_small_logo.bti'),
                        )
                    safe_copyfile(
                        os.path.join(
                            scenedata_dirpath,
                            language,
                            'courseselect',
                            'timg',
                            with_page_index_xfix_func(
                                index,
                                f'coname_{COURSE_TO_LABEL_IMAGE_NAME[course_name]}.bti',
                            ),
                        ),
                        os.path.join(course_images_dirpath, 'track_name.bti'),
                    )
                    safe_copyfile(
                        os.path.join(
                            scenedata_dirpath,
                            language,
                            'courseselect',
                            'timg',
                            with_page_index_xfix_func(
                                index,
                                f'cop_{COURSE_TO_PREVIEW_IMAGE_NAME[course_name]}.bti',
                            ),
                        ),
                        os.path.join(course_images_dirpath, 'track_image.bti'),
                    )
                else:
                    safe_copyfile(
                        os.path.join(
                            scenedata_dirpath,
                            language,
                            'mapselect',
                            'timg',
                            with_page_index_xfix_func(
                                index,
                                f'mozi_map{COURSE_TO_LABEL_IMAGE_NAME[course_name]}.bti',
                            ),
                        ),
                        os.path.join(course_images_dirpath, 'track_name.bti'),
                    )
                    safe_copyfile(
                        os.path.join(
                            scenedata_dirpath,
                            language,
                            'mapselect',
                            'timg',
                            with_page_index_xfix_func(
                                index,
                                f'battlemapsnap{COURSE_TO_PREVIEW_IMAGE_NAME[course_name]}.bti',
                            ),
                        ),
                        os.path.join(course_images_dirpath, 'track_image.bti'),
                    )

            # Audio stream files.
            if not is_battle_stage and (index or 0) < len(audio_stream_filepaths):
                (
                    normal_audio_stream_filepath,
                    fast_audio_stream_filepath,
                ) = audio_stream_filepaths[index or 0][j]
                safe_copyfile(
                    normal_audio_stream_filepath,
                    os.path.join(custom_course_dirpath, 'lap_music_normal.ast'),
                )
                safe_copyfile(
                    fast_audio_stream_filepath,
                    os.path.join(custom_course_dirpath, 'lap_music_fast.ast'),
                )

    # Post processing for proper perusal.
    if humanreadable_formats:
        for rootdir, dirnames, filenames in os.walk(dirpath):
            dirnames.sort()
            filenames.sort()
            for filename in filenames:
                filepath = os.path.join(rootdir, filename)
                stem, ext = os.path.splitext(filepath)
                if ext == '.bti':
                    convert_bti_to_png(filepath, f'{stem}.png')
                elif ext == '.ast':
                    metadata = ast_converter.get_ast_info(filepath)
                    if metadata['audio_format'] == 'PCM':
                        ast_converter.convert_to_wav(filepath, f'{stem}.wav')

    return page_count, len(os.listdir(dirpath))


def get_tilt_setting_from_bol_file(course_filepath: str) -> int:
    BOL_MAGIC = b'0015'
    TILT_SETTING_OFFSET = 0x04

    with open(course_filepath, 'rb') as f:
        data = f.read()

    # If the start of the BOL file can be located [once] in the RARC archive, the BOL file can be
    # read directly without having to extract the archive first, which would be slower. This
    # shortcut only possible if the RARC file is uncompressed.
    if data[:4] == b'RARC':
        bol_offset = data.find(BOL_MAGIC)
        if bol_offset > 0:
            if data.find(BOL_MAGIC, bol_offset + len(BOL_MAGIC)) < 0:
                with open(course_filepath, 'r+b') as f:
                    f.seek(bol_offset + TILT_SETTING_OFFSET)
                    return f.read(1)[0]

    # Otherwise, extract the RARC file, and locate the BOL file in the directory.
    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        rarc.extract(course_filepath, tmp_dir)

        course_dirpath = os.path.join(tmp_dir, os.listdir(tmp_dir)[0])
        bol_filepath = os.path.join(
            course_dirpath,
            next(p for p in os.listdir(course_dirpath) if p.endswith('.bol')),
        )

        with open(bol_filepath, 'r+b') as f:
            f.seek(TILT_SETTING_OFFSET)
            return f.read(1)[0]


def patch_music_id_in_bol_file(course_filepath: str, track_index: int) -> None:
    assert course_filepath.endswith('.arc')
    assert 0 <= track_index < RACE_AND_BATTLE_COURSE_COUNT

    MUSIC_IDS = (
        36,
        34,
        33,
        50,
        40,
        37,
        35,
        42,
        51,
        41,
        38,
        45,
        43,
        44,
        47,
        49,
        58,
        53,
        54,
        59,
        52,
        56,
    )
    assert len(MUSIC_IDS) == RACE_AND_BATTLE_COURSE_COUNT == len(set(MUSIC_IDS))

    music_id = MUSIC_IDS[track_index]

    BOL_MAGIC = b'0015'
    MUSIC_ID_OFFSET = 0x19  # https://wiki.tockdom.com/wiki/BOL_(File_Format)

    with open(course_filepath, 'rb') as f:
        data = f.read()

    # If the start of the BOL file can be located [once] in the RARC archive, the BOL file can be
    # edited directly without having to extract the archive first, which would be slower. This
    # shortcut only possible if the RARC file is uncompressed.
    if data[:4] == b'RARC':
        bol_offset = data.find(BOL_MAGIC)
        if bol_offset > 0:
            if data.find(BOL_MAGIC, bol_offset + len(BOL_MAGIC)) < 0:
                with open(course_filepath, 'r+b') as f:
                    f.seek(bol_offset + MUSIC_ID_OFFSET)
                    f.write(bytes([music_id]))
                return

    # Otherwise, extract the RARC file, locate the BOL file in the directory, patch the BOL file,
    # and re-pack the RARC archive.
    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        rarc.extract(course_filepath, tmp_dir)

        course_dirpath = os.path.join(tmp_dir, os.listdir(tmp_dir)[0])
        bol_filepath = os.path.join(
            course_dirpath,
            next(p for p in os.listdir(course_dirpath) if p.endswith('.bol')),
        )

        with open(bol_filepath, 'r+b') as f:
            f.seek(MUSIC_ID_OFFSET)
            f.write(bytes([music_id]))

        remove_file(course_filepath)  # It may be a hard link; unlink early.

        rarc.pack(course_dirpath, course_filepath)


def repack_course_arc_file(archive_filepath: str, new_dirname: str) -> None:
    """
    Extracts a RARC archive, renames its root directory and its files, and re-packs it.
    """
    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        rarc.extract(archive_filepath, tmp_dir)

        dirnames = os.listdir(tmp_dir)
        if len(dirnames) != 1:
            msg = (
                f'Unable to rename entries in "{archive_filepath}". Unexpected '
                'number of root entries in directory.'
            )
            raise MKDDExtenderError(msg)

        dirname = dirnames[0]
        dirpath = os.path.join(tmp_dir, dirname)
        new_dirpath = os.path.join(tmp_dir, new_dirname)
        rename(dirpath, new_dirpath)

        course_name = new_dirname
        course_name = course_name.removesuffix('l')
        if course_name.endswith('2') and not course_name.startswith('mini'):
            course_name = course_name[:-1]

        # Files that contain "_" in their names need to be renamed as well to the course name.
        for filename in os.listdir(new_dirpath):
            if '_' in filename:
                filepath = os.path.join(new_dirpath, filename)
                if os.path.isfile(filepath):
                    parts = filename.split('_', maxsplit=1)
                    new_filename = f'{course_name}_{parts[1]}'
                    new_filepath = os.path.join(new_dirpath, new_filename)
                    rename(filepath, new_filepath)

        remove_file(archive_filepath)  # It may be a hard link; unlink early.

        rarc.pack(new_dirpath, archive_filepath)


def convert_bti_to_image(filepath: str) -> Image.Image:
    assert filepath.endswith('.bti')

    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        filename = os.path.basename(filepath)
        tmp_filepath = os.path.join(tmp_dir, filename[: -len('.bti')] + '.png')

        wimgt_name = 'wimgt.exe' if windows else 'wimgt-mac' if macos else 'wimgt'
        wimgt_path = os.path.join(tools_dir, 'wimgt', wimgt_name)
        command = (wimgt_path, 'decode', filepath, '-o', '-d', tmp_filepath)

        try:
            if 0 == run(command):
                return Image.open(tmp_filepath).copy()
        except Exception:
            pass

    try:
        return bti.BTI(open(filepath, 'rb')).render()
    except Exception:
        return None


def convert_bti_to_png(src_filepath: str, dst_filepath: str) -> None:
    assert src_filepath.endswith('.bti')

    os.makedirs(os.path.dirname(dst_filepath), exist_ok=True)

    wimgt_name = 'wimgt.exe' if windows else 'wimgt-mac' if macos else 'wimgt'
    wimgt_path = os.path.join(tools_dir, 'wimgt', wimgt_name)
    command = (wimgt_path, 'decode', src_filepath, '-o', '-d', dst_filepath)

    if 0 != run(command) or not os.path.isfile(dst_filepath):
        # Fall back to the `bti` module if `wimgt` fails.
        with open(src_filepath, 'rb') as f:
            bti.BTI(f).render().save(dst_filepath)
        if not os.path.isfile(dst_filepath):
            msg = f'Error occurred while converting image file ("{src_filepath}").'
            raise RuntimeError(msg)


def convert_png_to_bti(src_filepath: str, dst_filepath: str, image_format: str) -> None:
    assert src_filepath.endswith('.png')

    os.makedirs(os.path.dirname(dst_filepath), exist_ok=True)

    wimgt_name = 'wimgt.exe' if windows else 'wimgt-mac' if macos else 'wimgt'
    wimgt_path = os.path.join(tools_dir, 'wimgt', wimgt_name)
    command = (
        wimgt_path,
        'encode',
        src_filepath,
        '--n-mipmaps=0',
        '-o',
        '-d',
        dst_filepath,
        '-x',
        f'BTI.{image_format}',
    )

    if 0 != run(command):
        msg = f'Error occurred while converting image file ("{src_filepath}").'
        raise RuntimeError(msg)

    # Wrap S/T fields will be zeroed. It's been advised to do this:
    #
    #   > After converting with wimgt, hex edit the bytes at 0x06 and 0x07 to both be “00”. This
    #   > will ensure that the images are not messed up on Nintendont.
    #
    # Dolphin does not show any difference with or without these bytes set.
    zero_bti_wrap_values(dst_filepath)


def zero_bti_wrap_values(filepath: str) -> None:
    with open(filepath, 'r+b') as f:
        f.seek(0x06)
        f.write(bytes((0x00, 0x00)))


def extract_bti_wrap_values(filepath: str) -> tuple[int, int]:
    with open(filepath, 'rb') as f:
        f.seek(0x06)
        wrap_st = f.read(2)
        return wrap_st[0], wrap_st[1]


def copy_or_link_bti_image(src_filepath: str, dst_filepath: str) -> None:
    wrap_st = extract_bti_wrap_values(src_filepath)
    if wrap_st == (0x00, 0x00):
        make_link(src_filepath, dst_filepath)
        return

    remove_file(dst_filepath)  # It may be a hard link; unlink early.

    shutil.copyfile(src_filepath, dst_filepath)
    zero_bti_wrap_values(dst_filepath)


def conform_bti_image(filepath: str, width: int, height: int, image_format: str) -> None:
    assert filepath.endswith('.bti')

    with open(filepath, 'rb') as f:
        src_image_format, _src_alpha, src_width, src_height = struct.unpack('>bbHH', f.read(6))

    KNOWN_IMAGE_FORMATS = {f.value: f.name for f in bti.ImageFormat}
    if src_image_format not in KNOWN_IMAGE_FORMATS:
        msg = f'Unrecognized image format: 0x{src_image_format:02X}'
        raise MKDDExtenderError(msg)
    src_image_format = KNOWN_IMAGE_FORMATS[src_image_format]

    if src_image_format == image_format and width == src_width and height == src_height:
        return

    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        filename = os.path.basename(filepath)
        tmp_filepath_png = os.path.join(tmp_dir, filename[: -len('.bti')] + '.png')

        image = convert_bti_to_image(filepath)
        image = image.resize((width, height), resample=RESAMPLING_FILTER, reducing_gap=3.0)
        image.save(tmp_filepath_png)

        remove_file(filepath)  # It may be a hard link; unlink early.

        convert_png_to_bti(tmp_filepath_png, filepath, image_format)


def crop_image_sides(image: Image.Image) -> Image.Image:
    bbox = list(image.getbbox())
    bbox[1] = 0
    bbox[3] = image.height
    return image.crop(bbox)


def split_image(image: Image.Image) -> list[Image.Image]:
    image = crop_image_sides(image)

    width = image.width
    height = image.height

    for w in range(width):
        for h in range(height):
            r, g, b, a = image.getpixel((w, h))
            if (r, g, b, a) != (0, 0, 0, 0):
                break
        else:
            left_image = image.crop((0, 0, w, height))
            right_images = split_image(image.crop((w + 1, 0, width, height)))
            return [left_image, *right_images]

    return [image]


def add_controls_to_title_image(
    filepath: str,
    language: str,
    use_alternative_buttons: bool,
) -> None:
    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        title_filename = os.path.basename(filepath)
        tmp_filepath = os.path.join(tmp_dir, title_filename[: -len('.bti')] + '.png')

        convert_bti_to_png(filepath, tmp_filepath)

        controls_filename = 'yx_buttons.png' if use_alternative_buttons else 'dpad_up_down.png'
        controls_filepath = os.path.join(data_dir, 'controls', controls_filename)
        controls_image = Image.open(controls_filepath)
        slash_filepath = os.path.join(data_dir, 'controls', 'slash.png')
        slash_image = Image.open(slash_filepath)
        slash_image = slash_image.convert('RGBA')

        title_image = Image.open(tmp_filepath)
        title_image = title_image.convert('RGBA')

        canvas_width = title_image.width
        canvas_height = title_image.height

        words = split_image(title_image)
        if language == 'Spanish':
            words = words[0::2]  # Drop "UN" and "UNA" in Spanish, as otherwise it's too crowded.
        words.append(slash_image)
        words.append(controls_image)

        effective_width = sum(img.width for img in words)

        available_width = canvas_width - effective_width

        MAX_SPACING = 10
        spaces = len(words) - 1
        spacing = min(MAX_SPACING, available_width // spaces)
        spacing_width = spacing * spaces

        margin_width = max(0, available_width - spacing_width)
        offset = max(0, margin_width // 2)

        ops = []
        for word in words:
            ops.append((word, (offset, 0)))
            offset += spacing + word.width

        image = Image.new('RGBA', (canvas_width, canvas_height))
        for word, box in reversed(ops):
            image.alpha_composite(word, dest=box)
        image.save(tmp_filepath)

        remove_file(filepath)  # It may be a hard link; unlink early.

        convert_png_to_bti(tmp_filepath, filepath, 'IA4')


def build_page_numbers_image(page_number: int, page_count: int) -> Image.Image:
    image, _overflow = build_text_image_from_bitmap_font(
        f'{page_number}/{page_count}',
        80,
        16,
        2,
        0,
        0.6,
        0.5,
    )
    image = crop_image_sides(image)
    image = pad_image_sides(image, 80 - image.width, 0)
    return image


def add_page_number_to_cup_name_image(filepath: str, page_number: int, page_count: int) -> None:
    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        cupname_filename = os.path.basename(filepath)
        tmp_filepath = os.path.join(tmp_dir, cupname_filename[: -len('.bti')] + '.png')

        convert_bti_to_png(filepath, tmp_filepath)

        cupname_image = Image.open(tmp_filepath)
        original_mode = cupname_image.mode  # Original mode is 'LA'.
        cupname_image = cupname_image.convert('RGBA')
        canvas_width = cupname_image.width
        canvas_height = cupname_image.height

        numbers_image = build_page_numbers_image(page_number, page_count)
        numbers_image = numbers_image.resize(
            (int(numbers_image.width * 0.75), numbers_image.height),
            resample=RESAMPLING_FILTER,
            reducing_gap=3.0,
        )

        needed_margin = int(numbers_image.width / 1.5)
        cropped_cupname_image = crop_image_sides(cupname_image)
        available_margin = (cupname_image.width - cropped_cupname_image.width) // 2

        margin = max(0, needed_margin - available_margin)
        cropped_cupname_image = cropped_cupname_image.resize(
            (cropped_cupname_image.width - margin * 2, cropped_cupname_image.height),
            resample=RESAMPLING_FILTER,
            reducing_gap=3.0,
        )

        image = Image.new('RGBA', (canvas_width, canvas_height))
        image.paste(cropped_cupname_image, ((canvas_width - cropped_cupname_image.width) // 2, 0))
        image.alpha_composite(
            numbers_image,
            dest=(canvas_width - numbers_image.width, canvas_height - numbers_image.height),
        )
        image = image.convert(original_mode)
        image.save(tmp_filepath)

        remove_file(filepath)  # It may be a hard link; unlink early.

        convert_png_to_bti(tmp_filepath, filepath, 'IA4')


def add_page_number_to_preview_image(filepath: str, page_number: int, page_count: int) -> None:
    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        cupname_filename = os.path.basename(filepath)
        tmp_filepath = os.path.join(tmp_dir, cupname_filename[: -len('.bti')] + '.png')

        convert_bti_to_png(filepath, tmp_filepath)

        preview_image = Image.open(tmp_filepath)
        original_mode = preview_image.mode
        preview_image = preview_image.convert('RGBA')
        canvas_width = preview_image.width
        canvas_height = preview_image.height

        numbers_image = build_page_numbers_image(page_number, page_count)

        image = Image.new('RGBA', (canvas_width, canvas_height))
        image.paste(preview_image, (0, 0))
        image.alpha_composite(numbers_image, dest=(canvas_width - numbers_image.width, 3))
        image = image.convert(original_mode)
        image.save(tmp_filepath)

        remove_file(filepath)  # It may be a hard link; unlink early.

        convert_png_to_bti(tmp_filepath, filepath, 'CMPR')


CHARACTERS = (
    '0',
    '1',
    '2',
    '3',
    '4',
    '5',
    '6',
    '7',
    '8',
    '9',
    '+',
    '-',
    ':',
    '!',
    '.',
    '?',
    '/',
    'A',
    'B',
    'C',
    'D',
    'E',
    'F',
    'G',
    'H',
    'I',
    'J',
    'K',
    'L',
    'M',
    'N',
    'O',
    'P',
    'Q',
    'R',
    'S',
    'T',
    'U',
    'V',
    'W',
    'X',
    'Y',
    'Z',
    "'",
    '"',
    '&',
    'Ä',
    'Ë',
    'Ï',
    'Ö',
    'Ü',
    'Á',
    'É',
    'Í',
    'Ó',
    'Ú',
    'À',
    'È',
    'Ì',
    'Ò',
    'Ù',
    'Â',
    'Ê',
    'Î',
    'Ô',
    'Û',
    'Ç',
    'ẞ',
    'Ñ',
    '¡',
    '¿',
    'i',
    'カ',
    'ッ',
    'プ',
    'コ',
    'ー',
    'ス',
)
CHARACTER_SET = set(CHARACTERS)
CHARACTER_INDEX = {c: i for i, c in enumerate(CHARACTERS)}
CHARACTER_IMAGE_MAP = {}
CHARACTER_DEFAULT_PADDING = 8
CHARACTER_PADDING_REMOVAL = {
    ':': (3, 3),
    '!': (3, 3),
    '¡': (3, 3),
    '.': (3, 3),
    '/': (2, 2),
    'A': (2, 0),
    'Á': (2, 0),
    'À': (1, 0),
    'F': (0, 1),
    'I': (4, 4),
    'Í': (4, 2),
    'Ì': (2, 4),
    'J': (1, 0),
    'L': (0, 2),
    'P': (0, 1),
    'T': (0, 3),
    'V': (1, 1),
    'X': (-3, -1),
    "'": (8, 8),
    '"': (3, 3),
    'i': (4, 7),
}
"""
Some characters, due to their shape, can benefit from a smaller padding. It makes some letter
combination such as "TA" less awkward, as otherwise the gap between the lower part in "T", and the
upper part in "A" is too great; it would almost look like as a word separation.
"""

JAPANESE_CHARACTER_SET = {'カ', 'ッ', 'プ', 'コ', 'ー', 'ス'}
JAPANESE_CHARACTER_SPACING_OVERRIDE = -22
"""
A hardcoded value determined empirically so that Japanese characters combined with non-Japanese
character do not overlap.
"""

FOREGROUND_CHARACTERS = {"'"}
"""
Set of characters that will be drawn on top of the rest. This idea is seen in the stock Bowser's
Castle text image, where the apostrophe doesn't respect the depth of its position in the list of
letters from right to left.
"""


def pad_image_sides(image: Image.Image, left_padding: int, right_padding: int) -> Image.Image:
    result = Image.new(image.mode, (image.width + left_padding + right_padding, image.height))
    result.paste(image, (left_padding, 0))
    return result


def build_text_image_from_bitmap_font(
    text: str,
    width: int,
    height: int,
    character_spacing: int,
    word_spacing: int,
    horizontal_scaling: float,
    vertical_scaling: float,
) -> (Image.Image, bool):
    text = text.upper()
    text = re.sub(r'\bWII\b', 'Wii', text)  # Allow minuscules in this special case.
    character_spacing -= CHARACTER_DEFAULT_PADDING * 2
    word_spacing -= CHARACTER_DEFAULT_PADDING * 2
    if horizontal_scaling <= 0.0 or 1.0 < horizontal_scaling:
        horizontal_scaling = 1.0
    if vertical_scaling <= 0.0 or 1.0 < vertical_scaling:
        vertical_scaling = 1.0

    image_groups = []
    for word in text.split():
        word_images = []

        for c in word.strip():
            if c not in CHARACTER_SET:
                continue

            if c not in CHARACTER_IMAGE_MAP:
                index = CHARACTER_INDEX[c]
                character_filepath = os.path.join(data_dir, 'fonts', 'mkdd', f'{index:0>4}.png')
                character_image = Image.open(character_filepath).convert('RGBA')
                padding_removal = CHARACTER_PADDING_REMOVAL.get(c, (0, 0))
                left_padding = CHARACTER_DEFAULT_PADDING - padding_removal[0]
                right_padding = CHARACTER_DEFAULT_PADDING - padding_removal[1]
                character_image = pad_image_sides(character_image, left_padding, right_padding)
                CHARACTER_IMAGE_MAP[c] = character_image
            else:
                character_image = CHARACTER_IMAGE_MAP[c]

            if (horizontal_scaling, vertical_scaling) != (1.0, 1.0):
                new_width = max(1, round(character_image.width * horizontal_scaling))
                new_height = max(1, round(character_image.height * vertical_scaling))
                character_image = character_image.resize(
                    (new_width, new_height),
                    resample=RESAMPLING_FILTER,
                    reducing_gap=3.0,
                )

            character_image.character = c

            word_images.append(character_image)

        if word_images:
            image_groups.append(word_images)

    required_width = 0
    if word_spacing > 0 and image_groups:
        required_width += word_spacing * (len(image_groups) - 1)
    for word_images in image_groups:
        for image in word_images:
            required_width += image.width
        if character_spacing > 0 and word_images:
            required_width += character_spacing * (len(word_images) - 1)
        for prev_character_image, character_image in itertools.pairwise(word_images):
            prev_c = prev_character_image.character
            c = character_image.character
            if (c in JAPANESE_CHARACTER_SET) != (prev_c in JAPANESE_CHARACTER_SET):
                required_width += JAPANESE_CHARACTER_SPACING_OVERRIDE - character_spacing
                character_image.character_spacing_override = JAPANESE_CHARACTER_SPACING_OVERRIDE
    required_height = (image_groups[0][0].height if image_groups[0] else 0) if image_groups else 0
    if required_width < 1 or required_height < 1:
        return Image.new('RGBA', (width, height)), False

    offset = 0
    ops = []
    for i, word_images in enumerate(image_groups):
        offset += word_spacing if i else 0
        for j, character_image in enumerate(word_images):
            if hasattr(character_image, 'character_spacing_override'):
                offset += character_image.character_spacing_override
            else:
                offset += character_spacing if j else 0
            ops.append((character_image, (offset, 0)))
            offset += character_image.width

    placeholder = Image.new('RGBA', (required_width, required_height))
    for character_image, box in reversed(ops):
        if character_image.character not in FOREGROUND_CHARACTERS:
            placeholder.alpha_composite(character_image, source=(0, 0), dest=box)
    for character_image, box in reversed(ops):
        if character_image.character in FOREGROUND_CHARACTERS:
            placeholder.alpha_composite(character_image, source=(0, 0), dest=box)
    placeholder = placeholder.crop(placeholder.getbbox())

    image = Image.new('RGBA', (width, height))
    image.paste(placeholder, ((width - placeholder.width) // 2, (height - placeholder.height) // 2))
    overflow = placeholder.width > width or placeholder.height > height
    return image, overflow


def generate_bti_image_from_bitmap_font(
    text: str,
    width: int,
    height: int,
    image_format: str,
    background: tuple[int, int, int, int],
    filepath: str,
    default_scale: float | None = None,
    postprocessing_callback: Callable[[], Image] | None = None,
) -> None:
    assert filepath.endswith('.bti')

    words = text.split()
    multiline = height > 32 and len(words) > 1

    if default_scale is None:
        if height <= 32:
            default_scale = 0.95  # Close to the scale in the stock images when height is 32 pixels.
        else:
            default_scale = 1.0

    if multiline:
        lines = None
        diff = None
        for i in range(len(words) - 1):
            candidate = (' '.join(words[: i + 1]), ' '.join(words[i + 1 :]))
            candidate_diff = abs(len(candidate[0]) - len(candidate[1]))
            if lines is None or candidate_diff < diff:
                diff = candidate_diff
                lines = candidate
    else:
        lines = (' '.join(words),)

    FONT_HEIGHT = 32

    vertical_scale = min(default_scale, height / len(lines) / FONT_HEIGHT)

    line_image_height = math.ceil(FONT_HEIGHT * vertical_scale)

    line_images = []
    for line in lines:
        # Some heuristics that seem to provide good results for a wide variety of lengths.
        margin = 0
        if width >= 208:
            if len(line) < 7:
                spacing = -12, 2
                margin = 15
            elif len(line) < 10:
                spacing = -12, 2
                margin = 10
            elif len(line) < 14:
                spacing = -12, 2
                margin = 5
            elif len(line) < 20:
                spacing = -5, 5
            else:
                spacing = 1, 9
        else:
            if len(line) < 7:
                spacing = -12, 2
                margin = 3
            elif len(line) < 10:
                spacing = -3, 3
                margin = 1
            elif len(line) < 14:
                spacing = -1, 6
            elif len(line) < 20:
                spacing = 1, 7
            else:
                spacing = 1, 9

        line_image_width = width - margin * 2

        # Iteratively find a scale that makes the line fit in the image of the requested dimensions.
        for scale in range(100, 40, -1):
            image, overflow = build_text_image_from_bitmap_font(
                line,
                line_image_width,
                line_image_height,
                *spacing,
                scale / 100,
                vertical_scale,
            )
            if not overflow:
                line_images.append((image, margin))
                break
        else:
            break

    if len(line_images) == len(lines):
        image_with_background = Image.new('RGBA', (width, height), background)

        offset_y = (height - len(lines) * line_image_height) // 2
        for line_image, margin in line_images:
            image_with_background.alpha_composite(line_image, dest=(margin, offset_y))
            offset_y += line_image.height

        if postprocessing_callback is not None:
            image_with_background = postprocessing_callback(image_with_background)

        with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
            tmp_filepath = os.path.join(
                tmp_dir,
                f'{os.path.splitext(os.path.basename(filepath))[0]}.png',
            )
            image_with_background.save(tmp_filepath)

            remove_file(filepath)  # It may be a hard link; unlink early.

            convert_png_to_bti(tmp_filepath, filepath, image_format)

        return

    # Fallback to implementation based on the TrueType font.
    generate_bti_image(text, width, height, image_format, background, filepath)


def generate_bti_image(
    text: str,
    width: int,
    height: int,
    image_format: str,
    background: tuple[int, int, int, int],
    filepath: str,
) -> None:
    assert filepath.endswith('.bti')

    filtered_text = ''
    for c in text:
        if c.lower() in ' abcdefghijklmnopqrstuvwxyz0123456789$!?:#%@+-':
            filtered_text += c

    filtered_text = ' '.join(filtered_text.split())

    if not filtered_text:
        filtered_text = '?'
    filtered_text = filtered_text.upper()

    text_image = Image.new('RGBA', (width, height))
    draw = ImageDraw.Draw(text_image)

    font_filepath = os.path.join(data_dir, 'fonts', 'SuperMario256.ttf')

    # Add some margin so that the text is not too close to the edges.
    HORIZNOTAL_MARGIN = 1
    VERTICAL_MARGIN = 1

    for size in range(2, 100):
        font = ImageFont.truetype(font_filepath, size)
        stroke_width = max(3, size // 10)
        left, top, right, bottom = draw.textbbox(
            (width // 2, height // 2),
            filtered_text,
            font=font,
            anchor='mm',
            stroke_width=stroke_width,
        )
        w = right - left
        h = bottom - top
        if w + HORIZNOTAL_MARGIN >= width or h + VERTICAL_MARGIN >= height:
            size -= 1
            font = ImageFont.truetype(font_filepath, size)
            stroke_width = max(3, size // 10)
            break

    # NOTE: Besides the efforts to draw the text in the middle of the image, it's still slightly
    # misaligned. This could be Pillow's fault, or flaws in the font file. To ensure that it's
    # centered, and that it's not cropped slightly in any edge, it will be drawn on a slightly
    # larger canvas, then stripped, then pasted in the center of an empty canvas with the final
    # size, and then composited with the final background color.

    TEXT_IMAGE_MARGIN = 50

    text_image = Image.new('RGBA', (width + TEXT_IMAGE_MARGIN, height + TEXT_IMAGE_MARGIN))
    draw = ImageDraw.Draw(text_image)
    draw.text(
        ((width + TEXT_IMAGE_MARGIN) // 2, (height + TEXT_IMAGE_MARGIN) // 2),
        filtered_text,
        font=font,
        anchor='mm',
        fill=(255, 255, 255, 255),
        stroke_width=stroke_width,
        stroke_fill=(0, 0, 0, 255),
    )

    text_image = text_image.crop(text_image.getbbox())
    offset_x = (width - text_image.size[0]) // 2
    offset_y = (height - text_image.size[1]) // 2

    tmp_image = Image.new('RGBA', (width, height))
    tmp_image.paste(text_image, (offset_x, offset_y))

    image = Image.new('RGBA', (width, height), background)
    image = Image.alpha_composite(image, tmp_image)

    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        tmp_filepath = os.path.join(
            tmp_dir,
            f'{os.path.splitext(os.path.basename(filepath))[0]}.png',
        )
        image.save(tmp_filepath)

        remove_file(filepath)  # It may be a hard link; unlink early.

        convert_png_to_bti(tmp_filepath, filepath, image_format)


def conform_audio_file(filepath: str, mix_to_mono: bool, downsample_sample_rate: int) -> None:
    if not mix_to_mono and not downsample_sample_rate:
        return

    ast_info = ast_converter.get_ast_info(filepath)
    if ast_info['audio_format'] != 'PCM':
        log.warning(
            f'Skipping audio conforming ("{filepath}"); audio format ({ast_info["audio_format"]}) '
            'not supported',
        )
        return

    bit_depth = ast_info['bit_depth']
    channel_count = ast_info['channel_count']
    sample_rate = ast_info['sample_rate']

    if channel_count not in (1, 2, 4):
        msg = (
            f'Unsupported channel count ({channel_count}) in "{filepath}". '
            'Expected 1, 2, or 4 channels.'
        )
        raise MKDDExtenderError(msg)

    needs_mixing = mix_to_mono and channel_count != 1
    needs_downsampling = downsample_sample_rate and sample_rate != downsample_sample_rate

    if not needs_mixing and not needs_downsampling:
        return

    log.info(f'Conforming audio file ("{filepath}")...')

    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        wav_filepath = os.path.join(
            tmp_dir,
            os.path.splitext(os.path.basename(filepath))[0] + '.wav',
        )
        ast_converter.convert_to_wav(filepath, wav_filepath)

        with wave.open(wav_filepath, 'rb') as f:
            real_sample_count = f.getnframes()
            data = f.readframes(real_sample_count)

        if needs_mixing:
            if channel_count == 4:
                data = audioop.tomono(data, bit_depth // 8, 1.0, 1.0)
                channel_count = 2
            if channel_count == 2:
                data = audioop.tomono(data, bit_depth // 8, 1.0, 1.0)
                channel_count = 1

        sample_rate_ratio = 1
        if needs_downsampling:
            data, _state = audioop.ratecv(
                data,
                bit_depth // 8,
                channel_count,
                sample_rate,
                downsample_sample_rate,
                None,
            )
            sample_rate_ratio = downsample_sample_rate / sample_rate
            sample_rate = downsample_sample_rate

        with wave.open(wav_filepath, 'wb') as f:
            f: wave.Wave_write
            f.setsampwidth(bit_depth // 8)
            f.setnchannels(channel_count)
            f.setframerate(sample_rate)
            f.writeframes(data)
            new_real_sample_count = f.getnframes()

        sample_count = ast_info['sample_count']
        loop_start = ast_info['loop_start']
        loop_end = ast_info['loop_end']

        sample_count = min(new_real_sample_count, round(sample_rate_ratio * sample_count))
        loop_start = min(new_real_sample_count, round(sample_rate_ratio * loop_start))
        loop_end = min(new_real_sample_count, round(sample_rate_ratio * loop_end))

        # If the audio has been resampled, let the last block size be auto-determined.
        last_block_size = ast_info['last_block_size'] if sample_rate_ratio == 1 else None

        remove_file(filepath)  # It may be a hard link; unlink early.

        ast_converter.convert_to_ast(
            wav_filepath,
            filepath,
            looped=ast_info['looped'],
            sample_count=sample_count,
            loop_start=loop_start,
            loop_end=loop_end,
            volume=ast_info['volume'],
            last_block_size=last_block_size,
        )


def patch_bnr_file(iso_tmp_dir: str) -> None:
    files_dirpath = os.path.join(iso_tmp_dir, 'files')
    bnr_filepath = os.path.join(files_dirpath, 'opening.bnr')

    checksum = md5sum(bnr_filepath)
    if checksum == '1b187557206eb4ea072a4882f37a4966':
        region = 'E'
    elif checksum == '953470f151856f512fc08ef36cc872e6':
        region = 'P'
    elif checksum == 'a5315f8bdd9bc56331bac1a6af5e195c':
        region = 'J'
    else:
        region = None

    # Replace the image data with the pre-generated raw data. The raw data was generated with the
    # `bnrparser.py` tool (part of pyisotools), after converting the `banner.png` file and isolating
    # the image data (bytes between 0x0020 and 0x1820).

    log.info(f'Replacing banner image in BNR file ("{bnr_filepath}")...')

    raw_filepath = os.path.join(data_dir, 'banner', 'banner.raw')
    with open(raw_filepath, 'rb') as f:
        raw_data = f.read()

    IMAGE_OFFSET = 0x0020
    IMAGE_LENGTH = 0x1800

    with open(bnr_filepath, 'r+b') as f:
        f.seek(IMAGE_OFFSET)
        f.write(raw_data)
        assert f.tell() == IMAGE_OFFSET + IMAGE_LENGTH

    log.info('Banner image replaced.')

    if region is None:
        log.warning('Unrecognized BNR file. Game title will not be modified.')
        return

    log.info(f'Tweaking game title in BNR file ("{bnr_filepath}")...')

    # If the BNR file is an original, "Extended!!" will be appended to the game title (or titles, in
    # the PAL version).

    with open(bnr_filepath, 'rb') as f:
        data = bytearray(f.read())

    TITLE_OFFSET = 0x1860
    NEXT_TITLE_OFFSET_STEP = 0x0140

    title_offsets = list(range(TITLE_OFFSET, len(data), NEXT_TITLE_OFFSET_STEP))

    if region != 'J':
        EXCLAMATION_MARKS = b'!!'
        LABEL = b' Extended!!'
    else:
        EXCLAMATION_MARKS = bytes((0x81, 0x49, 0x81, 0x49))
        LABEL = b'\x20\x83G\x83N\x83X\x83e\x83\x93\x83h' + bytes((0x81, 0x49, 0x81, 0x49))

    for title_offset in title_offsets:
        title_end_idx = data.find(EXCLAMATION_MARKS, title_offset) + len(EXCLAMATION_MARKS)
        for i, c in enumerate(LABEL):
            data[title_end_idx + i] = c

    with open(bnr_filepath, 'wb') as f:
        f.write(data)

    log.info('Game title tweaked.')


def patch_title_lines(
    use_alternative_buttons: bool,
    battle_stages_enabled: bool,
    iso_tmp_dir: str,
) -> None:
    files_dirpath = os.path.join(iso_tmp_dir, 'files')
    scenedata_dirpath = os.path.join(files_dirpath, 'SceneData')

    log.info('Patching title lines...')

    for language in LANGUAGES:
        language_dirpath = os.path.join(scenedata_dirpath, language)
        if not os.path.isdir(language_dirpath):
            continue

        titleline_dirpath = os.path.join(language_dirpath, 'titleline')
        timg_dir = os.path.join(titleline_dirpath, 'timg')
        scrn_dir = os.path.join(titleline_dirpath, 'scrn')

        title_filenames = ['selectcourse.bti', 'selectcup.bti']
        if battle_stages_enabled:
            title_filenames.append('selectmap.bti')

        for title_filename in title_filenames:
            title_filepath = os.path.join(timg_dir, title_filename)
            log.info(f'Modifying {title_filepath}...')
            add_controls_to_title_image(title_filepath, language, use_alternative_buttons)

        # Gradient colors are specified in the BLO file, which we want to avoid in the controls
        # icons. Also, avoid the game blurrying the images.
        menu_title_line_blo_filepath = os.path.join(scrn_dir, 'menu_title_line.blo')

        log.info(f'Patching BLO file ("{menu_title_line_blo_filepath}")...')

        with open(menu_title_line_blo_filepath, 'r+b') as f:
            # For some reason, the game was setting the dimensions to 654x38, but the actual
            # resolution of the BTI files is 512x32. This was making the text blurry unnecessarily,
            # and we can use the extra space gain for the controls icon.
            f.seek(0x22C8)
            width, height = struct.unpack('>ff', f.read(4 * 2))
            if (width, height) == (654.0, 38.0):
                f.seek(0x22C8)
                f.write(struct.pack('>ff', 512.0, 32.0))
            else:
                log.warning(
                    "Unexpected dimensions in BLO file. Titles' dimensions will not be updated.",
                )

            # Each corner has its own color, although only the two at the top (the first
            # two) were yellow.
            f.seek(0x2310)
            top_left, top_right, bottom_left, bottom_right = struct.unpack('>LLLL', f.read(4 * 4))
            if (top_left, top_right, bottom_left, bottom_right) == (
                0xFFFF00FF,
                0xFFFF00FF,
                0xFFFFFFFF,
                0xFFFFFFFF,
            ):
                f.seek(0x2310)
                f.write(struct.pack('>LLLL', 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF))
            else:
                log.warning(
                    "Unexpected colors in BLO file. Titles' color gradient will not be "
                    'desaturated.',
                )

    log.info('Title lines patched.')


def with_page_index_suffix(page_index: int, path: str) -> str:
    stem, ext = os.path.splitext(path)
    stem = stem[: -len(str(page_index))] + str(page_index)
    return stem + ext


def with_page_index_infix(page_index: int, path: str) -> str:
    dirname = os.path.dirname(path)
    filename = os.path.basename(path)
    filename = list(filename)
    filename[1] = str(page_index)
    filename = ''.join(filename)
    return os.path.join(dirname, filename)


def patch_cup_names(args: argparse.Namespace, page_count: int, iso_tmp_dir: str) -> None:
    files_dirpath = os.path.join(iso_tmp_dir, 'files')
    scenedata_dirpath = os.path.join(files_dirpath, 'SceneData')

    log.info('Patching cup names...')

    for language in LANGUAGES:
        language_dirpath = os.path.join(scenedata_dirpath, language)
        if not os.path.isdir(language_dirpath):
            continue

        courseselect_dirpath = os.path.join(language_dirpath, 'courseselect')
        timg_dir = os.path.join(courseselect_dirpath, 'timg')

        cupname_filenames = (
            'cupname_flower_cup.bti',
            'cupname_mushroom_cup.bti',
            'cupname_reverse2_cup.bti',
            'cupname_special_cup.bti',
            'cupname_star_cup.bti',
        )

        for cupname_filename in cupname_filenames:
            cupname_filepath = os.path.join(timg_dir, cupname_filename)
            log.info(f'Modifying {cupname_filepath}...')

            new_cupname_filepath = with_page_index_suffix(0, cupname_filepath)
            if args.extender_cup and 'reverse2' not in cupname_filename:
                # Preserve original images, which are used by the Extender Cup in its cup name list.
                shutil.copyfile(cupname_filepath, new_cupname_filepath)
            else:
                rename(cupname_filepath, new_cupname_filepath)
            cupname_filepath = new_cupname_filepath

            extender_cup = args.extender_cup and 'reverse2' in cupname_filename

            for page_index in range(page_count - 1):
                page_index += 1

                page_cupname_filepath = with_page_index_suffix(page_index, cupname_filepath)
                make_link(cupname_filepath, page_cupname_filepath)

                if not args.skip_cup_names or extender_cup:
                    if extender_cup:
                        remove_file(page_cupname_filepath)
                        generate_bti_image_from_bitmap_font(
                            EXTENDER_CUP_LABEL[language],
                            LABEL_IMAGE_SIZE[0],
                            LABEL_IMAGE_SIZE[1],
                            'IA4',
                            (0, 0, 0, 0),
                            page_cupname_filepath,
                            default_scale=1.0,
                        )
                    add_page_number_to_cup_name_image(
                        page_cupname_filepath,
                        page_index + 1,
                        page_count,
                    )
                make_link(
                    page_cupname_filepath,
                    page_cupname_filepath.replace('courseselect', 'lanplay'),
                )

            if not args.skip_cup_names or extender_cup:
                if extender_cup:
                    remove_file(cupname_filepath)
                    generate_bti_image_from_bitmap_font(
                        EXTENDER_CUP_LABEL[language],
                        LABEL_IMAGE_SIZE[0],
                        LABEL_IMAGE_SIZE[1],
                        'IA4',
                        (0, 0, 0, 0),
                        cupname_filepath,
                        default_scale=1.0,
                    )
                add_page_number_to_cup_name_image(cupname_filepath, 1, page_count)
            make_link(cupname_filepath, cupname_filepath.replace('courseselect', 'lanplay'))

        if args.extender_cup:
            convert_png_to_bti(
                os.path.join(data_dir, 'extender_cup', 'cup_logo.png'),
                os.path.join(timg_dir, 'cuppictreverse2.bti'),
                'CMPR',
            )

            text = EXTENDER_CUP_PREVIEW_TEXT[language].format(page_count * 16)
            generate_bti_image_from_bitmap_font(
                text,
                *PREVIEW_IMAGE_SIZE,
                'CMPR',
                (0, 0, 0, 255),
                os.path.join(timg_dir, 'extender_cup_preview.bti'),
            )

    if args.extender_cup:
        cup2d_dir = os.path.join(scenedata_dirpath, 'cup2d')
        for i, filename in enumerate(('cup_gold.png', 'cup_silver.png', 'cup_bronze.png')):
            convert_png_to_bti(
                os.path.join(data_dir, 'extender_cup', filename),
                os.path.join(cup2d_dir, f'cupe{i + 1}.bti'),
                'CMPR',
            )

        race2d_timg_dir = os.path.join(files_dirpath, 'mram', 'mram_race2d', 'timg')
        convert_png_to_bti(
            os.path.join(data_dir, 'extender_cup', 'cup_small_logo.png'),
            os.path.join(race2d_timg_dir, 'cup_pict_reverse2.bti'),
            'RGB5A3',
        )

        shutil.copy(
            os.path.join(data_dir, 'extender_cup', 'cup.bmd'),
            os.path.join(files_dirpath, 'AwardData', 'award_alltour', 'awardallcuptour.bmd'),
        )

        mram_locate_dirpath = os.path.join(files_dirpath, 'MRAM_Locale')
        for language in LANGUAGES:
            language_dirpath = os.path.join(mram_locate_dirpath, language)
            if not os.path.isdir(language_dirpath):
                continue

            # Stock images do not use the full width of the image. This is fine-tweaked depending on
            # the language.
            width_scale = 0.75
            if language in ('French', 'Italian', 'Spanish'):
                width_scale = 0.9
            limited_width = int(LABEL_IMAGE_SIZE[0] * width_scale)

            generate_bti_image_from_bitmap_font(
                EXTENDER_CUP_LABEL[language],
                limited_width,
                LABEL_IMAGE_SIZE[1],
                'IA4',
                (0, 0, 0, 0),
                os.path.join(language_dirpath, 'mramloc', 'timg', 'resultcupname_reverse2_cup.bti'),
                default_scale=0.75,
                postprocessing_callback=lambda image, limited_width=limited_width: pad_image_sides(
                    image,
                    0,
                    LABEL_IMAGE_SIZE[0] - limited_width,
                ),
            )

    log.info('Cup names patched.')


def execute_script(filepath: str, exec_locals: dict) -> None:
    try:
        with open(filepath, encoding='utf-8') as f:
            script = f.read()
    except Exception as e:
        message = f'Unable to open "{filepath}" script file'
        detailed_text = str(e)
        e = MKDDExtenderError(f'{message}: {e}')
        e.text = f'{message}.'
        e.detailed_text = detailed_text
        raise

    exec_locals['__file__'] = os.path.normpath(filepath)

    try:
        exec(script, globals(), exec_locals)  # pylint: disable=exec-used
    except Exception as e:
        message = f'Unhandled exception while executing "{filepath}" script'
        detailed_text = f'{e}:\n\n{traceback.format_exc()}'
        e = MKDDExtenderError(f'{message}:\n\n{detailed_text}')
        e.text = f'{message}.'
        e.detailed_text = detailed_text
        raise


def meld_courses(
    args: argparse.Namespace,
    paths: list[str],
    tracks_is_dir: bool,
    raise_if_canceled: callable,
    iso_tmp_dir: str,
) -> tuple[dict | list]:
    replaces_data = {}
    minimap_data = {}
    cheat_codes_data = {'US': {}, 'PAL': {}, 'JP': {}, 'US_DEBUG': {}}
    tilt_setting_data = {}
    alternative_audio_data = {}
    matching_audio_override_data = {}
    added_course_names = []
    added_author_names = []
    battle_stages_enabled = False

    files_dirpath = os.path.join(iso_tmp_dir, 'files')

    if not paths:
        # The existence of the "Cours0" directory is used to determine whether the ISO has been
        # previously extended; the directory will be created even when no new course will be added.
        os.mkdir(os.path.join(files_dirpath, 'Cours0'))

        return (
            replaces_data,
            minimap_data,
            cheat_codes_data,
            tilt_setting_data,
            alternative_audio_data,
            matching_audio_override_data,
            added_course_names,
            added_author_names,
            battle_stages_enabled,
        )

    stream_dirpath = os.path.join(files_dirpath, 'AudioRes', 'Stream')
    course_dirpath = os.path.join(files_dirpath, 'Course')
    coursename_dirpath = os.path.join(files_dirpath, 'CourseName')
    staffghosts_dirpath = os.path.join(files_dirpath, 'StaffGhosts')
    scenedata_dirpath = os.path.join(files_dirpath, 'SceneData')

    SUPPORTED_CODE_PATCHES = tuple(
        name.lower().replace(' ', '-')
        for name, *_rest in OPTIONAL_ARGUMENTS['Code Patches']
        if name != '---'
    )
    enabled_code_patches = tuple(
        name for name in SUPPORTED_CODE_PATCHES if getattr(args, name.replace('-', '_'))
    )
    automatically_enabled_code_patches = collections.defaultdict(dict)

    raise_if_canceled()

    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tracks_tmp_dir:
        # Unpack ZIP archives (or copy directory is pre-unpacked) to their respective directories.
        prefix_to_nodename = {}
        processed = 0
        log.info('Preparing custom courses...')
        if tracks_is_dir:
            battle_stages_enabled = False
            for prefix in PREFIXES_WITH_BATTLE_STAGES:
                track_index = int(prefix[1:3]) - 1
                if track_index < RACE_TRACK_COUNT:
                    continue
                for path in paths:
                    filename = os.path.basename(path)
                    if filename.startswith(prefix):
                        battle_stages_enabled = True
                        break
                if battle_stages_enabled:
                    break
            page_course_count = (
                RACE_AND_BATTLE_COURSE_COUNT if battle_stages_enabled else RACE_TRACK_COUNT
            )
            prefixes = PREFIXES_WITH_BATTLE_STAGES if battle_stages_enabled else PREFIXES
            for prefix in prefixes:
                for path in paths:
                    filename = os.path.basename(path)
                    if filename.startswith(prefix):
                        track_dirpath = os.path.join(tracks_tmp_dir, prefix)
                        log.info(f'Extracting and flattening "{path}" into "{track_dirpath}"...')
                        extract_and_flatten(path, track_dirpath)
                        unwrap_custom_track(track_dirpath)
                        prefix_to_nodename[prefix] = filename
                        processed += 1
                        raise_if_canceled()
                        break
                else:
                    # Check whether full pages have been sourced on the first missing prefix.
                    if prefix_to_nodename and len(prefix_to_nodename) % page_course_count == 0:
                        break

                    msg = f'No track assigned to slot {prefix}.'
                    raise MKDDExtenderError(msg)
        else:
            # Since there is not common multiple, the course count can be used to determine whether
            # custom battle stages are present.
            assert MAX_PAGES == 10  # If the number of extra pages grows, this assumption breaks.
            battle_stages_enabled = len(paths) % RACE_AND_BATTLE_COURSE_COUNT == 0
            page_course_count = (
                RACE_AND_BATTLE_COURSE_COUNT if battle_stages_enabled else RACE_TRACK_COUNT
            )
            prefixes = PREFIXES_WITH_BATTLE_STAGES if battle_stages_enabled else PREFIXES
            for i, path in enumerate(paths):
                prefix = prefixes[i]
                filename = os.path.basename(path)
                track_dirpath = os.path.join(tracks_tmp_dir, prefix)
                log.info(f'Extracting and flattening "{path}" into "{track_dirpath}"...')
                extract_and_flatten(path, track_dirpath)
                unwrap_custom_track(track_dirpath)
                prefix_to_nodename[prefix] = filename
                processed += 1
                raise_if_canceled()
        if processed > 0:
            log.info(f'{processed} custom courses have been processed.')
        else:
            log.warning('No archive has been processed.')

        raise_if_canceled()

        extra_page_count = len(prefix_to_nodename) // page_course_count
        total_page_count = extra_page_count + 1

        initial_page_number = max(1, args.initial_page_number or 0)
        if initial_page_number > total_page_count:
            msg = (
                f'Initial page number has been set to {initial_page_number}, but only '
                f'{total_page_count} pages have been configured.'
            )
            raise MKDDExtenderError(msg)

        # RARC file gets too large, and causes a crash. Reducing image size is a workaround.
        # However, if extended memory has been set, the retail dimensions can be used instead.
        preview_image_factor = 1
        label_image_factor = 1
        if not args.extended_memory:
            if total_page_count <= 2:
                preview_image_factor = 1
            else:
                preview_image_factor = 2 / total_page_count
                if battle_stages_enabled:
                    preview_image_factor *= 0.95
            preview_image_size = (
                round(PREVIEW_IMAGE_SIZE[0] * preview_image_factor),
                round(PREVIEW_IMAGE_SIZE[1] * preview_image_factor),
            )
            battle_stages_preview_image_size = (
                round(BATTLE_STAGES_PREVIEW_IMAGE_SIZE[0] * preview_image_factor),
                round(BATTLE_STAGES_PREVIEW_IMAGE_SIZE[1] * preview_image_factor),
            )

            if total_page_count <= 7:
                label_image_factor = 1
            else:
                label_image_factor = 7 / total_page_count
            if total_page_count >= 7 and battle_stages_enabled:
                label_image_factor *= 0.95
            label_image_size = (
                round(LABEL_IMAGE_SIZE[0] * label_image_factor),
                round(LABEL_IMAGE_SIZE[1] * label_image_factor),
            )
            battle_stages_label_image_size = (
                round(LABEL_IMAGE_SIZE[0] * label_image_factor),
                round(LABEL_IMAGE_SIZE[1] * label_image_factor),
            )
        else:
            preview_image_size = PREVIEW_IMAGE_SIZE
            label_image_size = LABEL_IMAGE_SIZE
            battle_stages_preview_image_size = BATTLE_STAGES_PREVIEW_IMAGE_SIZE
            battle_stages_label_image_size = LABEL_IMAGE_SIZE

        downscale_preview_images = preview_image_factor != 1
        downscale_label_images = label_image_factor != 1

        # Populate dictionary with checksums from all the stock AST files.
        audio_tracks_checksums = {}
        for filename in os.listdir(stream_dirpath):
            ast_filepath = os.path.join(stream_dirpath, filename)
            checksum = md5sum(ast_filepath)
            audio_tracks_checksums[checksum] = filename

            raise_if_canceled()

        # Rename original directories.
        new_course_dirpath = with_page_index_suffix(0, course_dirpath)
        new_coursename_dirpath = with_page_index_suffix(0, coursename_dirpath)
        new_staffghosts_dirpath = with_page_index_suffix(0, staffghosts_dirpath)
        rename(course_dirpath, new_course_dirpath)
        rename(coursename_dirpath, new_coursename_dirpath)
        rename(staffghosts_dirpath, new_staffghosts_dirpath)
        course_dirpath = new_course_dirpath
        coursename_dirpath = new_coursename_dirpath
        staffghosts_dirpath = new_staffghosts_dirpath

        melded = 0

        raise_if_canceled()

        def meld_course(prefix: str, nodename: str) -> None:
            nonlocal melded

            track_dirpath = os.path.join(tracks_tmp_dir, prefix)
            page_index = ord(prefix[0]) - ord('A')
            page_index += 1
            track_index = int(prefix[1:3]) - 1
            assert 0 <= track_index < RACE_AND_BATTLE_COURSE_COUNT
            is_battle_stage = RACE_TRACK_COUNT <= track_index

            log.info(f'Melding "{nodename}" ("{track_dirpath}")...')
            melded += 1

            page_course_dirpath = with_page_index_suffix(page_index, course_dirpath)
            page_coursename_dirpath = with_page_index_suffix(page_index, coursename_dirpath)
            page_staffghosts_dirpath = with_page_index_suffix(page_index, staffghosts_dirpath)

            # Start off with a copy of the original directories. Relevant files will be replaced
            # next.
            if not os.path.isdir(page_course_dirpath):
                shutil.copytree(course_dirpath, page_course_dirpath, copy_function=make_link)
            if not os.path.isdir(page_coursename_dirpath):
                shutil.copytree(
                    coursename_dirpath,
                    page_coursename_dirpath,
                    copy_function=make_link,
                )
            if not os.path.isdir(page_staffghosts_dirpath):
                shutil.copytree(
                    staffghosts_dirpath,
                    page_staffghosts_dirpath,
                    copy_function=make_link,
                )

            raise_if_canceled()

            # Parse INI file.
            try:
                trackinfo_filepath = os.path.join(track_dirpath, 'trackinfo.ini')
                trackinfo = configparser.ConfigParser()
                trackinfo.read(trackinfo_filepath)
                trackname = trackinfo['Config']['trackname'] or 'Unnamed'
                author_name = trackinfo['Config']['author'] or 'Unknown'
                main_language = trackinfo['Config']['main_language']
                replaces = trackinfo['Config']['replaces']
                auxiliary_audio_track = trackinfo['Config'].get('auxiliary_audio_track')
                code_patches = trackinfo['Config'].get('code_patches', '')
            except Exception:
                log.warning(
                    f'Unable to locate `trackinfo.ini` in "{nodename}", or it is missing '
                    'the `trackname` field, `main_language` field, or `replaces` field.',
                )
                trackinfo = None
                trackname = prefix
                main_language = None
                replaces = None
                auxiliary_audio_track = None

            raise_if_canceled()

            replaces_data[(page_index, track_index)] = course_name_to_course(replaces)

            # Verify that a race track has not been assigned to a battle stage slot and viceversa.
            replaces_is_battle_stage = course_name_to_course(replaces).startswith('Mini')
            if is_battle_stage != replaces_is_battle_stage:
                msg = (
                    f'"{nodename}" (a custom '
                    f'{"battle stage" if replaces_is_battle_stage else "race track"} that replaces '
                    f'{replaces}) '
                    f'has been assigned to {COURSE_TO_NAME[COURSES[track_index]]} (a '
                    f'{"battle stage" if is_battle_stage else "race track"} slot).'
                )
                raise MKDDExtenderError(msg)

            # Verify that the required code patches for the track have been enabled.
            for code_patch in code_patches.replace('"', '').replace("'", '').split(','):
                code_patch = code_patch.strip().lower().replace(' ', '-')
                if not code_patch or code_patch in enabled_code_patches:
                    continue
                supported = code_patch in SUPPORTED_CODE_PATCHES
                if supported and args.code_patching_mode != 'Manual':
                    automatically_enabled_code_patches[code_patch][nodename] = None
                    continue
                message = f'Code patch "{code_patch}", required by "{nodename}", '
                if supported:
                    message += 'has not been enabled.'
                else:
                    message += 'is not supported.'
                if args.skip_code_patches_check:
                    log.warning(message)
                else:
                    if supported:
                        msg = (
                            f'{message} Enable the code patch, or re-run with '
                            '--skip-code-patches-check to circumvent this safety measure.'
                        )
                    else:
                        msg = (
                            f'{message} Re-run with --skip-code-patches-check to circumvent this '
                            'safety measure.'
                        )
                    raise MKDDExtenderError(msg)

            raise_if_canceled()

            added_course_names.append(trackname)
            added_author_names.append(author_name)

            if not is_battle_stage:
                if auxiliary_audio_track:
                    alternative_audio_data[prefix] = course_name_to_course(auxiliary_audio_track)
                elif replaces:
                    alternative_audio_data[prefix] = course_name_to_course(replaces)

            # Copy course files.
            track_filepath = os.path.join(track_dirpath, 'track.arc')
            if not os.path.isfile(track_filepath):
                msg = f'Unable to locate `track.arc` file in "{nodename}".'
                raise MKDDExtenderError(msg)
            track_mp_filepath = os.path.join(track_dirpath, 'track_mp.arc')
            if not os.path.isfile(track_mp_filepath):
                track_mp_filepath = track_filepath
            else:
                log.info(f'Located `track_mp.arc` file in "{nodename}".')
            if track_index == 0:
                track_50cc_filepath = os.path.join(track_dirpath, 'track_50cc.arc')
                if not os.path.isfile(track_50cc_filepath):
                    track_50cc_filepath = track_filepath
                else:
                    log.info(f'Located `track_50cc.arc` file in "{nodename}".')
                track_mp_50cc_filepath = os.path.join(track_dirpath, 'track_mp_50cc.arc')
                if not os.path.isfile(track_mp_50cc_filepath):
                    track_mp_50cc_filepath = track_mp_filepath
                else:
                    log.info(f'Located `track_mp_50cc.arc` file in "{nodename}".')
            if track_index == 0:
                page_track_filepath = os.path.join(
                    page_course_dirpath,
                    f'{COURSES[track_index]}2.arc',
                )
                page_track_mp_filepath = os.path.join(
                    page_course_dirpath,
                    f'{COURSES[track_index]}2L.arc',
                )
                page_track_50cc_filepath = os.path.join(
                    page_course_dirpath,
                    f'{COURSES[track_index]}.arc',
                )
                page_track_mp_50cc_filepath = os.path.join(
                    page_course_dirpath,
                    f'{COURSES[track_index]}L.arc',
                )
                make_link(track_filepath, page_track_filepath)
                make_link(track_mp_filepath, page_track_mp_filepath)
                make_link(track_50cc_filepath, page_track_50cc_filepath)
                make_link(track_mp_50cc_filepath, page_track_mp_50cc_filepath)

                patch_music_id_in_bol_file(page_track_filepath, track_index)
                patch_music_id_in_bol_file(page_track_mp_filepath, track_index)
                patch_music_id_in_bol_file(page_track_50cc_filepath, track_index)
                patch_music_id_in_bol_file(page_track_mp_50cc_filepath, track_index)

                raise_if_canceled()

                repack_course_arc_file(page_track_filepath, f'{COURSES[track_index].lower()}2')
                repack_course_arc_file(page_track_mp_filepath, f'{COURSES[track_index].lower()}2l')
                repack_course_arc_file(page_track_50cc_filepath, f'{COURSES[track_index].lower()}')
                repack_course_arc_file(
                    page_track_mp_50cc_filepath,
                    f'{COURSES[track_index].lower()}l',
                )
            else:
                page_track_filepath = os.path.join(
                    page_course_dirpath,
                    f'{COURSES[track_index]}.arc',
                )
                page_track_mp_filepath = os.path.join(
                    page_course_dirpath,
                    f'{COURSES[track_index]}L.arc',
                )
                make_link(track_filepath, page_track_filepath)
                make_link(track_mp_filepath, page_track_mp_filepath)

                patch_music_id_in_bol_file(page_track_filepath, track_index)
                patch_music_id_in_bol_file(page_track_mp_filepath, track_index)

                raise_if_canceled()

                repack_course_arc_file(page_track_filepath, f'{COURSES[track_index].lower()}')
                repack_course_arc_file(page_track_mp_filepath, f'{COURSES[track_index].lower()}l')

            tilt_setting_data[(page_index, track_index)] = get_tilt_setting_from_bol_file(
                page_track_filepath,
            )

            raise_if_canceled()

            # Copy GHT file.
            if not is_battle_stage:
                ght_filepath = os.path.join(track_dirpath, 'staffghost.ght')
                if os.path.isfile(ght_filepath):
                    page_ght_filepath = os.path.join(
                        page_staffghosts_dirpath,
                        f'{COURSES[track_index]}.ght',
                    )
                    make_link(ght_filepath, page_ght_filepath)
                else:
                    log.warning(f'Unable to locate `staffghost.ght` file in "{nodename}".')

            raise_if_canceled()

            # Force use of auxiliary audio track if argument has been provided and the custom race
            # track has the field defined.
            if not is_battle_stage:
                use_auxiliary_audio_track = auxiliary_audio_track and args.use_auxiliary_audio_track
                use_replacee_audio_track = replaces and args.use_replacee_audio_track
                use_alternative_audio_track = use_auxiliary_audio_track or use_replacee_audio_track

            def conform_and_copy_if_not_cached(
                src_ast_filepath: str,
                dst_ast_filepath: str,
                args: argparse.Namespace,
            ) -> None:
                # Before copying a AST file to destination, check whether its checksum already
                # exists, and, if so, insert an entry in the override table instead of copying the
                # file over.

                checksum = md5sum(src_ast_filepath)
                dst_ast_filename = os.path.basename(dst_ast_filepath)

                if checksum in audio_tracks_checksums:
                    cached_filename = audio_tracks_checksums[checksum]
                    matching_audio_override_data[dst_ast_filename] = cached_filename
                    log.info(
                        f'Reusing "{dst_ast_filename}" in place of "{cached_filename}" '
                        f'(shared checksum: "{checksum})."',
                    )
                    return

                audio_tracks_checksums[checksum] = dst_ast_filename

                make_link(src_ast_filepath, dst_ast_filepath)
                conform_audio_file(dst_ast_filepath, args.mix_to_mono, args.sample_rate)

            if not is_battle_stage:
                if not use_alternative_audio_track:
                    # Copy audio files. Unlike with the previous files, audio files are stored in
                    # the stock directory. The names of the audio files strategically start with a
                    # "X_" prefix to ensure they are inserted after the stock audio files.
                    lap_music_normal_filepath = os.path.join(track_dirpath, 'lap_music_normal.ast')
                    if not os.path.isfile(lap_music_normal_filepath):
                        # If there is only the fast version (single-lap course?), it will be used
                        # for both, and no warning is needed.
                        lap_music_normal_filepath = os.path.join(
                            track_dirpath,
                            'lap_music_fast.ast',
                        )
                    if os.path.isfile(lap_music_normal_filepath):
                        dst_ast_filepath = os.path.join(stream_dirpath, f'X_COURSE_{prefix}.ast')
                        conform_and_copy_if_not_cached(
                            lap_music_normal_filepath,
                            dst_ast_filepath,
                            args,
                        )

                        lap_music_fast_filepath = os.path.join(track_dirpath, 'lap_music_fast.ast')
                        if os.path.isfile(lap_music_fast_filepath):
                            dst_ast_filepath = os.path.join(
                                stream_dirpath,
                                f'X_FINALLAP_{prefix}.ast',
                            )
                            conform_and_copy_if_not_cached(
                                lap_music_fast_filepath,
                                dst_ast_filepath,
                                args,
                            )
                        else:
                            log.warning(
                                f'Unable to locate `lap_music_fast.ast` in "{nodename}". '
                                '`lap_music_normal.ast` will be used.',
                            )
                    else:
                        if auxiliary_audio_track:
                            course_name = COURSE_TO_NAME[
                                course_name_to_course(auxiliary_audio_track)
                            ]
                            log.info(
                                f'Unable to locate `lap_music_normal.ast` in "{nodename}". '
                                f'Auxiliary audio track ("{course_name}") will be used.',
                            )
                        elif replaces:
                            course_name = COURSE_TO_NAME[course_name_to_course(replaces)]
                            log.info(
                                f'Unable to locate `lap_music_normal.ast` in "{nodename}". '
                                f'Replacee\'s audio track ("{course_name}") will be used.',
                            )
                        else:
                            log.warning(
                                f'Unable to locate `lap_music_normal.ast` in "{nodename}". Luigi '
                                "Circuit's sound track will be used.",
                            )
                else:
                    if auxiliary_audio_track:
                        course_name = COURSE_TO_NAME[course_name_to_course(auxiliary_audio_track)]
                        log.info(f'Auxiliary audio track ("{course_name}") will be used.')
                    else:
                        course_name = COURSE_TO_NAME[course_name_to_course(replaces)]
                        log.info(f'Replacee\'s audio track ("{course_name}") will be used.')

            course_images_dirpath = os.path.join(track_dirpath, 'course_images')

            raise_if_canceled()

            def find_and_conform_or_generate_image_path(
                language: str,
                filename: str,
                width: int,
                height: int,
                image_format: str,
                background: tuple[int, int, int, int],
                margin: float | None = None,
            ) -> str:
                # pylint: disable=cell-var-from-loop

                filepath = os.path.join(course_images_dirpath, language, filename)
                if os.path.isfile(filepath):
                    conform_bti_image(filepath, width, height, image_format)
                    return filepath

                if main_language:
                    filepath = os.path.join(course_images_dirpath, main_language, filename)
                    if os.path.isfile(filepath):
                        # No need to generate warning in this case. This is acceptable.
                        conform_bti_image(filepath, width, height, image_format)
                        return filepath

                for lang in LANGUAGES:
                    filepath = os.path.join(course_images_dirpath, lang, filename)
                    if os.path.isfile(filepath):
                        log.warning(
                            f'Unable to locate `{filename}` in "{nodename}" for '
                            f'current language ({language}). Image for {lang} will be used.',
                        )
                        conform_bti_image(filepath, width, height, image_format)
                        return filepath

                log.warning(
                    f'Unable to locate `{filename}` in "{nodename}" for {language}. '
                    'An auto-generated image will be provided.',
                )

                if margin is not None:
                    padding = int(width * margin)
                    width -= padding * 2

                    def postprocessing_callback(image: Image.Image) -> Image.Image:
                        return pad_image_sides(image, padding, padding)

                else:
                    postprocessing_callback = None

                filepath = os.path.join(course_images_dirpath, language, filename)
                generate_bti_image_from_bitmap_font(
                    trackname,
                    width,
                    height,
                    image_format,
                    background,
                    filepath,
                    postprocessing_callback=postprocessing_callback,
                )
                return filepath

            raise_if_canceled()

            # Copy course logo.
            expected_languages = os.listdir(page_coursename_dirpath)
            expected_languages = tuple(lang for lang in LANGUAGES if lang in expected_languages)
            if not expected_languages:
                msg = f'Unable to locate language directories in "{nodename}" for course logo.'
                raise MKDDExtenderError(msg)
            for language in expected_languages:
                logo_filepath = find_and_conform_or_generate_image_path(
                    language,
                    'track_big_logo.bti',
                    208,
                    104,
                    'RGB5A3',
                    (0, 0, 0, 0),
                )

                raise_if_canceled()

                page_coursename_language_dirpath = os.path.join(page_coursename_dirpath, language)
                os.makedirs(page_coursename_language_dirpath, exist_ok=True)

                page_coursename_filepath = os.path.join(
                    page_coursename_language_dirpath,
                    f'{COURSES[track_index]}_name.bti',
                )
                copy_or_link_bti_image(logo_filepath, page_coursename_filepath)

            expected_languages = os.listdir(scenedata_dirpath)
            expected_languages = tuple(lang for lang in LANGUAGES if lang in expected_languages)
            if not expected_languages:
                msg = f'Unable to locate `SceneData/language` directories in "{nodename}".'
                raise MKDDExtenderError(msg)

            preview_image_partial_name = COURSE_TO_PREVIEW_IMAGE_NAME[COURSES[track_index]]
            label_image_partial_name = COURSE_TO_LABEL_IMAGE_NAME[COURSES[track_index]]
            if not is_battle_stage:
                preview_filename = f'cop_{preview_image_partial_name}.bti'
                label_filename = f'coname_{label_image_partial_name}.bti'
            else:
                preview_filename = f'battlemapsnap{preview_image_partial_name}.bti'
                label_filename = f'mozi_map{label_image_partial_name}.bti'

            with_page_index_xfix_func = (
                with_page_index_infix if is_battle_stage else with_page_index_suffix
            )

            new_preview_filename = with_page_index_xfix_func(0, preview_filename)
            new_label_filename = with_page_index_xfix_func(0, label_filename)

            appselect_dirname = 'mapselect' if is_battle_stage else 'courseselect'

            if page_index == 1:
                # Rename original filenames.
                for language in expected_languages:
                    appselect_dirpath = os.path.join(
                        scenedata_dirpath,
                        language,
                        appselect_dirname,
                        'timg',
                    )
                    lanplay_dirpath = os.path.join(scenedata_dirpath, language, 'lanplay', 'timg')
                    rename(
                        os.path.join(appselect_dirpath, preview_filename),
                        os.path.join(appselect_dirpath, new_preview_filename),
                    )
                    rename(
                        os.path.join(appselect_dirpath, label_filename),
                        os.path.join(appselect_dirpath, new_label_filename),
                    )
                    rename(
                        os.path.join(lanplay_dirpath, label_filename),
                        os.path.join(lanplay_dirpath, new_label_filename),
                    )

                    raise_if_canceled()

            preview_filename = new_preview_filename
            label_filename = new_label_filename

            if is_battle_stage:
                course_preview_image_size = battle_stages_preview_image_size
                course_label_image_size = battle_stages_label_image_size
            else:
                course_preview_image_size = preview_image_size
                course_label_image_size = label_image_size

            raise_if_canceled()

            # Copy preview image and label image.
            page_preview_filename = with_page_index_xfix_func(page_index, preview_filename)
            page_label_filename = with_page_index_xfix_func(page_index, label_filename)
            for language in expected_languages:
                appselect_dirpath = os.path.join(
                    scenedata_dirpath,
                    language,
                    appselect_dirname,
                    'timg',
                )
                lanplay_dirpath = os.path.join(scenedata_dirpath, language, 'lanplay', 'timg')

                raise_if_canceled()

                preview_filepath = find_and_conform_or_generate_image_path(
                    language,
                    'track_image.bti',
                    *course_preview_image_size,
                    'CMPR',
                    (0, 0, 0, 255),
                )
                page_preview_filepath = os.path.join(appselect_dirpath, page_preview_filename)
                copy_or_link_bti_image(preview_filepath, page_preview_filepath)

                raise_if_canceled()

                label_filepath = find_and_conform_or_generate_image_path(
                    language,
                    'track_name.bti',
                    *course_label_image_size,
                    'IA4',
                    (0, 0, 0, 0),
                    margin=0.05 if is_battle_stage else 0.0,
                )
                page_label_filepath = os.path.join(appselect_dirpath, page_label_filename)
                copy_or_link_bti_image(label_filepath, page_label_filepath)

                raise_if_canceled()

                if not args.lan_choose_character_and_kart:
                    # the course name graphics are no longer used on LANSelectMode for lanchoosecharkart v1.2+
                    label_filepath = find_and_conform_or_generate_image_path(
                        language,
                        'track_name.bti',
                        *course_label_image_size,
                        'IA4',
                        (0, 0, 0, 0),
                    )
                    page_label_filepath = os.path.join(lanplay_dirpath, page_label_filename)
                    copy_or_link_bti_image(label_filepath, page_label_filepath)

            raise_if_canceled()

            # Gather minimap values.
            minimap_filepath = os.path.join(track_dirpath, 'minimap.json')
            try:
                with open(minimap_filepath, encoding='ascii') as f:
                    minimap_json = json.loads(f.read())
                minimap_data[(page_index, track_index)] = (
                    float(minimap_json['Top Left Corner X']),
                    float(minimap_json['Top Left Corner Z']),
                    float(minimap_json['Bottom Right Corner X']),
                    float(minimap_json['Bottom Right Corner Z']),
                    int(minimap_json['Orientation']),
                )
            except Exception as e:
                msg = f'Unable to parse minimap data in "{nodename}": {e!s}.'
                raise MKDDExtenderError(msg) from e

            # Gather cheat codes for each region.
            if not args.skip_course_cheat_codes:
                for region, cheat_codes_data_region in cheat_codes_data.items():
                    filename = f'cheatcodes_{region}.ini'
                    filepath = os.path.join(track_dirpath, f'cheatcodes_{region}.ini')
                    if not os.path.isfile(filepath):
                        continue
                    try:
                        with open(filepath, encoding='utf-8') as f:
                            cheat_codes = f.read()
                        cheat_codes_data_region[(nodename, filename)] = cheat_codes
                    except Exception as e:
                        msg = (
                            f'Unable to read cheat codes file in "{nodename}" ("{filepath}"): '
                            f'{e!s}.'
                        )
                        raise MKDDExtenderError(msg) from e

        raise_if_canceled()

        # Copy files into the ISO temporary directory.
        log.info('Melding directories...')

        for prefix in prefixes[: len(prefix_to_nodename)]:
            nodename = prefix_to_nodename[prefix]

            try:
                meld_course(prefix, nodename)
            except MKDDExtenderCanceled:
                raise
            except (AssertionError, Exception) as e:
                error_message = f': {e!s}' if str(e) else ''
                msg = f'Unexpected error while processing "{nodename}"{error_message}'
                raise type(e)(msg) from e

        raise_if_canceled()

        # Downscale images to ensure space limits are met.
        if downscale_preview_images:
            log.info(
                f'Downscaling preview images to {preview_image_size[0]}x{preview_image_size[1]}...',
            )

            for language in LANGUAGES:
                courseselect_dirpath = os.path.join(
                    scenedata_dirpath,
                    language,
                    'courseselect',
                    'timg',
                )
                if os.path.isdir(courseselect_dirpath):
                    for filename in os.listdir(courseselect_dirpath):
                        if filename.startswith('cop_') and filename.endswith('.bti'):
                            filepath = os.path.join(courseselect_dirpath, filename)
                            conform_bti_image(filepath, *preview_image_size, 'CMPR')

                raise_if_canceled()

            if battle_stages_enabled:
                log.info(
                    'Downscaling battle stages preview images to '
                    f'{battle_stages_preview_image_size[0]}x{battle_stages_preview_image_size[1]}'
                    '...',
                )

                for language in LANGUAGES:
                    mapselect_dirpath = os.path.join(
                        scenedata_dirpath,
                        language,
                        'mapselect',
                        'timg',
                    )
                    if os.path.isdir(mapselect_dirpath):
                        for filename in os.listdir(mapselect_dirpath):
                            if 'ttlemapsnap' in filename and filename.endswith('.bti'):
                                filepath = os.path.join(mapselect_dirpath, filename)
                                conform_bti_image(
                                    filepath,
                                    *battle_stages_preview_image_size,
                                    'CMPR',
                                )

                    raise_if_canceled()

        if downscale_label_images:
            log.info(f'Downscaling label images to {label_image_size[0]}x{label_image_size[1]}...')

            for language in LANGUAGES:
                courseselect_dirpath = os.path.join(
                    scenedata_dirpath,
                    language,
                    'courseselect',
                    'timg',
                )
                if os.path.isdir(courseselect_dirpath):
                    for filename in os.listdir(courseselect_dirpath):
                        if filename.startswith('coname_') and filename.endswith('.bti'):
                            filepath = os.path.join(courseselect_dirpath, filename)
                            conform_bti_image(filepath, *label_image_size, 'IA4')

                raise_if_canceled()

            if battle_stages_enabled:
                log.info(
                    'Downscaling battle stages label images to '
                    f'{battle_stages_label_image_size[0]}x{battle_stages_label_image_size[1]}'
                    '...',
                )

                for language in LANGUAGES:
                    mapselect_dirpath = os.path.join(
                        scenedata_dirpath,
                        language,
                        'mapselect',
                        'timg',
                    )
                    if os.path.isdir(mapselect_dirpath):
                        for filename in os.listdir(mapselect_dirpath):
                            if 'zi_map' in filename and filename.endswith('.bti'):
                                filepath = os.path.join(mapselect_dirpath, filename)
                                conform_bti_image(filepath, *battle_stages_label_image_size, 'IA4')

                raise_if_canceled()

        raise_if_canceled()

        # Embed page number and page count in the preview image of the first battle stage in every
        # page.
        if battle_stages_enabled:
            for language in LANGUAGES:
                mapselect_dirpath = os.path.join(scenedata_dirpath, language, 'mapselect', 'timg')
                if not os.path.isdir(mapselect_dirpath):
                    continue
                for filename in os.listdir(mapselect_dirpath):
                    if not filename.endswith('ttlemapsnap1.bti'):
                        continue
                    page_index = ord(filename[1]) - ord('0')
                    assert 0 <= page_index < total_page_count
                    page_number = page_index + 1
                    image_filepath = os.path.join(mapselect_dirpath, filename)
                    add_page_number_to_preview_image(image_filepath, page_number, total_page_count)
                    raise_if_canceled()

        if melded > 0:
            log.info(f'{melded} directories melded.')
        else:
            log.warning('No directory has been melded.')

        # Potentially report which code patches have been automatically enabled.
        for code_patch, nodenames in automatically_enabled_code_patches.items():
            setattr(args, code_patch.replace('-', '_'), True)
            nodenames = ', '.join(f'"{nodename}"' for nodename in nodenames)
            log.info(f'`{code_patch}` has been automatically enabled as required by: {nodenames}')

    return (
        replaces_data,
        minimap_data,
        cheat_codes_data,
        tilt_setting_data,
        alternative_audio_data,
        matching_audio_override_data,
        added_course_names,
        added_author_names,
        battle_stages_enabled,
    )


def gather_audio_file_indices(
    iso_tmp_dir: str,
    alternative_audio_data: dict[str, str],
    matching_audio_override_data: dict[str, str],
) -> tuple:
    # The code generator needs the list of 32 integers with the file index of each audio track
    # mapped to each track.

    file_list = build_file_list(iso_tmp_dir)

    COURSE_STREAM_ORDER = {
        'BabyLuigi': ('BABY',),
        'Peach': ('BEACH',),
        'Daisy': ('CRUISER', 'BEACH'),  # With fallback.
        'Luigi': ('CIRCUIT',),
        'Mario': ('MCIRCUIT', 'CIRCUIT'),  # With fallback.
        'Yoshi': ('YCIRCUIT', 'CIRCUIT'),  # With fallback.
        'Nokonoko': ('HIWAY',),
        'Patapata': ('CITY', 'HIWAY'),  # With fallback.
        'Waluigi': ('STADIUM',),
        'Wario': ('COLOSSEUM', 'STADIUM'),  # With fallback.
        'Diddy': ('JUNGLE',),
        'Donkey': ('MOUNTAIN', 'JUNGLE'),  # With fallback.
        'Koopa': ('CASTLE',),
        'Rainbow': ('RAINBOW',),
        'Desert': ('DESERT',),
        'Snow': ('SNOW',),
    }

    SPEED_TYPES = ('COURSE', 'FINALLAP')

    stock_audio_track_indices = []
    for speed_type in SPEED_TYPES:
        for subnames in COURSE_STREAM_ORDER.values():
            filenames = tuple(f'{speed_type}_{subname}' for subname in subnames)
            for filename in filenames:
                appended = False
                for file_index, filepath in enumerate(file_list):
                    if filepath.endswith('.ast') and filename in filepath:
                        stock_audio_track_indices.append(file_index)
                        appended = True
                        break
                if appended:
                    break
            else:
                msg = (
                    f'Unable to locate a valid audio track candidate in the file list: {filenames}.'
                )
                raise MKDDExtenderError(msg)
    stock_audio_track_indices = tuple(stock_audio_track_indices)

    FALLBACK_AUDIO_COURSE = 'Luigi'
    course_stream_order = tuple(COURSE_STREAM_ORDER.keys())
    fallback_index = stock_audio_track_indices[course_stream_order.index(FALLBACK_AUDIO_COURSE)]
    fallback_finallap_index = stock_audio_track_indices[
        course_stream_order.index(FALLBACK_AUDIO_COURSE) + 16
    ]

    extra_page_count = len(alternative_audio_data) // 16

    audio_track_data = []
    for _ in range(extra_page_count):
        audio_track_data.append([fallback_index] * 16 + [fallback_finallap_index] * 16)
    audio_track_data.append(stock_audio_track_indices)

    for prefix, auxiliary_audio_track in alternative_audio_data.items():
        page_index = ord(prefix[0]) - ord('A')
        track_index = int(prefix[1:3]) - 1
        auxiliary_audio_index = course_stream_order.index(auxiliary_audio_track)
        mapped_offset = course_stream_order.index(COURSES[track_index])
        audio_track_data_page = audio_track_data[page_index]
        audio_track_data_page[mapped_offset] = stock_audio_track_indices[auxiliary_audio_index]
        audio_track_data_page[mapped_offset + 16] = stock_audio_track_indices[
            auxiliary_audio_index + 16
        ]

    for prefix in PREFIXES[: len(alternative_audio_data)]:
        page_index = ord(prefix[0]) - ord('A')
        track_index = int(prefix[1:3]) - 1
        assert 0 <= track_index <= 15

        for i, speed_type in enumerate(SPEED_TYPES):
            speed_type = f'X_{speed_type}'
            filename = f'{speed_type}_{prefix}.ast'

            if filename in matching_audio_override_data:
                filename = matching_audio_override_data[filename]

            for file_index, filepath in enumerate(file_list):
                if filepath.endswith('.ast') and filename in filepath:
                    mapped_offset = course_stream_order.index(COURSES[track_index])
                    audio_track_data[page_index][mapped_offset + i * 16] = file_index
                    break
            else:
                pass  # Fallback audio file index will be used.

    # Move stock indices to the front.
    audio_track_data = [audio_track_data[-1], *list(audio_track_data[:-1])]

    return tuple(tuple(indices) for indices in audio_track_data)


def verify_dol_checksum(args: argparse.Namespace, iso_tmp_dir: str) -> None:
    sys_dirpath = os.path.join(iso_tmp_dir, 'sys')
    dol_path = os.path.join(sys_dirpath, 'main.dol')

    assert os.path.isfile(dol_path)

    checksum = md5sum(dol_path)
    if checksum not in (
        'edb478baec557381d10137035a72bdcc',  # GM4E01
        '3a8e73b977368d1e53293d36f634e3c7',  # GM4P01
        '81f1b05c6650d65326f757bb25bad604',  # GM4J01
        'bfb79b2e98fb632d863bb39cb3ca6e08',  # GM4E01 (debug)
    ):
        message = f'DOL file ("{dol_path}") is not original. Unrecognized checksum: {checksum}.'
        if args.skip_dol_checksum_check:
            log.warning(message)
        else:
            msg = (
                f'{message} Re-run with --skip-dol-checksum-check to '
                'circumvent this safety measure.'
            )
            raise MKDDExtenderError(msg)


def get_game_id(iso_tmp_dir: str) -> str:
    sys_dirpath = os.path.join(iso_tmp_dir, 'sys')
    dol_path = os.path.join(sys_dirpath, 'main.dol')

    assert os.path.isfile(dol_path)

    with open(dol_path, 'rb') as f:
        data = f.read()
        game_id_offset = data.find(b'DOL-GM4')
        assert game_id_offset >= 0
        game_id_offset += len('DOL-')
        game_id = data[game_id_offset : game_id_offset + len('GM4x')] + b'01'
        game_id = game_id.decode('ascii')
        assert game_id in ('GM4E01', 'GM4P01', 'GM4J01')

    if game_id == 'GM4E01':
        boot_path = os.path.join(sys_dirpath, 'boot.bin')

        with open(boot_path, 'rb') as f:
            f.seek(0x23)
            DEBUG_BUILD_DATE = b'2004.07.05'
            data = f.read(len(DEBUG_BUILD_DATE))
            if data == DEBUG_BUILD_DATE:
                game_id += 'dbg'

    return game_id


CHEAT_CODE_PATTERN = re.compile(r'^([0-9a-fA-F]{8})\s*([0-9a-fA-F]{8})$')


def parse_cheat_codes(
    text: str,
    dol: dolreader.DolFile,
) -> list[tuple[int, str, int, int, int, int, int, bytes]] | str:
    cheat_codes = []

    in_string_write = False
    string_write_pending_lines = 0

    for line_index, line in enumerate(text.split('\n')):
        line_number = line_index + 1

        line = line.strip()
        if not line:
            continue

        if line[0] not in '0123456789abcdefABCEDF':
            # Skips commented lines that start with $, **, --, etc.
            continue

        matches = CHEAT_CODE_PATTERN.match(line)
        if matches is None:
            return (
                f'Ill-formed code at line #{line_number}:\n\n{line}\n\n'
                'Expected layout is `________ ________` (unencrypted).'
            )

        part1 = int(matches.group(1), base=16)
        part2 = int(matches.group(2), base=16)

        code_subtype = (part1 & 0b11000000000000000000000000000000) >> 30
        code_type = (part1 & 0b00111000000000000000000000000000) >> 27
        data_size = (part1 & 0b00000110000000000000000000000000) >> 25
        address = 0x80000000 | (part1 & 0b00000001111111111111111111111111)
        value = part2

        if not in_string_write:
            if (code_subtype, code_type) != (0, 0):
                return (
                    f'Unsupported code type at line #{line_number}:\n\n    {line}\n\n'
                    'Only `00______ ________`, `02______ ________`, `04______ ________`, and '
                    '`06______ ________` codes are supported.'
                )

            if data_size == 0 and value & 0xFFFFFF00 != 0:
                return (
                    f'Unsupported 8-bit write at line #{line_number}:\n\n    {line}\n\n'
                    'The implementation of this code type differs between the Action Replay '
                    'and Gecko code handler: only single-byte writes are supported.'
                )

            size = 0
            if data_size == 0:  # 8-bit write & fill
                size = 1  # We only support single-byte writes
            elif data_size == 1:  # 16-bit write & fill
                size = ((value >> 16) + 1) * 16 // 8
            elif data_size == 2:  # 32-bit write
                size = 4
            elif data_size == 3:  # String write
                size = value

            section_available, error_message = dol.check_section_and_grow_if_needed(address, size)
            if not section_available:
                return f'Unsupported code at line #{line_number}:\n\n    {line}\n\n{error_message}'

            cheat_codes.append(
                (
                    line_number,
                    line,
                    code_subtype,
                    code_type,
                    data_size,
                    address,
                    value,
                    bytearray(),
                ),
            )

            if data_size == 3:  # String write
                in_string_write = True
                string_write_pending_lines = (value + 7 if value % 8 else value) // 8
                if not string_write_pending_lines:
                    return (
                        f'Ill-formed code at line #{line_number}:\n\n    {line}\n\n'
                        'Detected string write code with 0 lines.'
                    )
        else:
            cheat_codes[-1][7].extend(struct.pack('>II', part1, part2))
            string_write_pending_lines -= 1
            if not string_write_pending_lines:
                in_string_write = False

    if string_write_pending_lines:
        return f'Expecting {string_write_pending_lines} more lines in string write code.'

    return cheat_codes


def bake_cheat_codes(
    cheat_codes_by_mod: dict[tuple[str, str], list[tuple]],
    dol: dolreader.DolFile,
) -> str:
    conflicts_message = ''

    memory_map = {}
    reported = set()

    for (mod_name, cheat_codes_filename), cheat_codes in cheat_codes_by_mod.items():
        for (
            line_number,
            line,
            code_subtype,
            code_type,
            data_size,
            address,
            value,
            string_payload,
        ) in cheat_codes:
            assert (code_subtype, code_type) == (0, 0)
            assert data_size in (0, 1, 2, 3)

            payload = b''

            if data_size == 0:  # 8-bit write & fill
                # NOTE: Action Replay and Gecko treat the multiplier differently: the former uses
                # all the leftover bytes, whereas the latter uses only the first 2 bytes, leaving
                # the 3rd leftover byte unused. Therefore, it is not possible to provide unambiguous
                # support for this code type (unless all bytes are `0x00`, in which case both
                # implementations are consistent: a single write is to be written).
                assert value & 0xFFFFFF00 == 0
                multiplier = 1
                value = value & 0x000000FF
                payload = struct.pack('>B', value) * multiplier

            elif data_size == 1:  # 16-bit write & fill
                multiplier = (value >> 16) + 1
                value = value & 0x0000FFFF
                payload = struct.pack('>H', value) * multiplier

            elif data_size == 2:  # 32-bit write
                payload = struct.pack('>I', value)

            elif data_size == 3:  # String write
                assert len(string_payload) % 8 == 0
                payload = string_payload[:value]

                line += '\n...'

            dol.seek(address)
            dol.write(payload)

            # All bytes in the payload will be inserted in the memory map. If a previous cheat code
            # has inserted a different value at the address, that's a conflict that must be
            # reported.
            for i, byte in enumerate(payload):
                byte_address = address + i
                if byte_address not in memory_map:
                    memory_map[byte_address] = (byte, mod_name, line_number, line)
                    continue

                other_byte, other_mod_name, other_line_number, other_line = memory_map[byte_address]
                if other_byte == byte:
                    continue

                report_key = (
                    mod_name,
                    line_number,
                    line,
                    other_mod_name,
                    other_line_number,
                    other_line,
                )
                if report_key in reported:
                    continue
                reported.add(report_key)

                if conflicts_message:
                    conflicts_message += '\n\n'

                conflicts_message += (
                    f'"{other_mod_name}" ({cheat_codes_filename}) at line #{other_line_number}:'
                    f'\n'
                    f'{textwrap.indent(other_line, " " * 4)}'
                    f'\n'
                    f'"{mod_name}" ({cheat_codes_filename}) at line #{line_number}:'
                    f'\n'
                    f'{textwrap.indent(line, " " * 4)}'
                )

    return conflicts_message


def patch_cheat_codes(
    args: argparse.Namespace,
    cheat_codes_text_by_mod: dict,
    dol_path: str,
) -> None:
    if not cheat_codes_text_by_mod:
        return

    log.info('Baking cheat codes...')

    with open(dol_path, 'rb') as f:
        dol = dolreader.DolFile(f)

        # Parse cheat codes.
        cheat_codes_by_mod = {}
        for (mod_name, cheat_codes_filename), cheat_codes_text in cheat_codes_text_by_mod.items():
            cheat_codes = parse_cheat_codes(cheat_codes_text, dol)
            if isinstance(cheat_codes, str):
                message = (
                    f'Error while parsing cheat codes in "{mod_name}" ({cheat_codes_filename})'
                )
                e = MKDDExtenderError(f'{message}:\n{cheat_codes}')
                e.text = f'{message}.'
                e.detailed_text = cheat_codes
                raise e
            cheat_codes_by_mod[(mod_name, cheat_codes_filename)] = cheat_codes

        # Bake cheat codes into DOL file.
        conflicts_message = bake_cheat_codes(cheat_codes_by_mod, dol)

        # Report whether conflicts have been encountered (i.e. two cheat codes that attempt to write
        # different values to the same memory address).
        if conflicts_message:
            message = (
                'The following conflicts were encountered while baking cheat codes:\n'
                f'{conflicts_message}'
            )
            if args.skip_cheat_codes_conflict_check:
                log.warning(message)
            else:
                rerun_message = (
                    'Re-run with --skip-cheat-codes-conflict-check to circumvent '
                    'this safety measure.'
                )
                e = MKDDExtenderError(f'{message}\n\n{rerun_message}')
                e.text = f'Conflicts were encountered while baking cheat codes. {rerun_message}'
                e.detailed_text = conflicts_message
                raise e

        dol.get_raw_data().seek(0)
        raw_data = dol.get_raw_data().read()

    with open(dol_path, 'wb') as f:
        f.write(raw_data)


def inject_gecko_cheat_codes(text: str, dol_path: str) -> None:
    log.info('Injecting Gecko cheat codes via GeckoLoader...')

    parsed_lines = []

    for line_index, line in enumerate(text.split('\n')):
        line_number = line_index + 1

        line = line.strip()
        if not line:
            continue

        if line[0] not in '0123456789abcdefABCEDF':
            # Skips commented lines that start with $, **, --, etc.
            continue

        matches = CHEAT_CODE_PATTERN.match(line)
        if matches is None:
            msg = (
                f'Ill-formed code at line #{line_number}:\n\n{line}\n\n'
                'Expected layout is `________ ________` (unencrypted).'
            )
            raise MKDDExtenderError(msg)

        part1 = int(matches.group(1), base=16)
        part2 = int(matches.group(2), base=16)

        parsed_lines.append(f'{part1:08X} {part2:08X}')

    text = '\n'.join(parsed_lines)
    if not text:
        log.warning('Gecko cheat codes are empty or are invalid; no cheat code will be injected.')
        return

    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as tmp_dir:
        tmp_filepath = pathlib.Path(tmp_dir) / 'general_gecko_cheat_codes.txt'
        tmp_filepath.write_text(text, encoding='utf-8')

        cli = GeckoLoader.GeckoLoaderCli('GeckoLoader')
        args = cli.parse_args(
            (
                dol_path,
                str(tmp_filepath),
                '--dest',
                dol_path,
                '--hooktype',
                'GX',
                '--txtcodes',
                'ALL',
                '--optimize',
                '--quiet',
            ),
        )
        cli._exec(args, tmp_dir)  # pylint: disable=protected-access


def patch_dol_file(
    args: argparse.Namespace,
    replaces_data: dict,
    minimap_data: dict,
    cheat_codes_data: dict,
    course_author_names: list[[tuple[str, str]]],
    tilt_setting_data: dict,
    alternative_audio_data: dict[str, str],
    matching_audio_override_data: dict[str, str],
    battle_stages_enabled: bool,
    iso_tmp_dir: str,
    game_id: str,
) -> None:
    sys_dirpath = os.path.join(iso_tmp_dir, 'sys')
    dol_path = os.path.join(sys_dirpath, 'main.dol')
    bi2_path = os.path.join(sys_dirpath, 'bi2.bin')

    assert os.path.isfile(dol_path)
    assert os.path.isfile(bi2_path)

    if game_id == 'GM4E01':
        cheat_codes_region = 'US'
        general_cheat_codes_region = 'NTSC-U'
        general_basic_cheat_codes = args.ntsc_u_basic_cheat_codes
        general_gecko_cheat_codes = args.ntsc_u_gecko_cheat_codes
    elif game_id == 'GM4P01':
        cheat_codes_region = 'PAL'
        general_cheat_codes_region = 'PAL'
        general_basic_cheat_codes = args.pal_basic_cheat_codes
        general_gecko_cheat_codes = args.pal_gecko_cheat_codes
    elif game_id == 'GM4J01':
        cheat_codes_region = 'JP'
        general_cheat_codes_region = 'NTSC-J'
        general_basic_cheat_codes = args.ntsc_j_basic_cheat_codes
        general_gecko_cheat_codes = args.ntsc_j_gecko_cheat_codes
    else:
        cheat_codes_region = 'US_DEBUG'
        general_cheat_codes_region = 'NTSC-J (Debug)'
        general_basic_cheat_codes = args.ntsc_u_debug_basic_cheat_codes
        general_gecko_cheat_codes = args.ntsc_u_debug_gecko_cheat_codes

    # These are the potential cheat codes sourced from each course mod.
    cheat_codes_text_by_mod = cheat_codes_data[cheat_codes_region]

    # ...and these are the general cheat codes defined at the application level.
    if args.basic_cheat_codes and general_basic_cheat_codes:
        general_cheat_codes_modname = f'General {general_cheat_codes_region} Cheat Codes'
        general_cheat_codes_filepath = 'defined in options'

        # If there is a single line, it can potentially be a filepath to a plain-text file.
        if len(general_basic_cheat_codes.strip().splitlines()) == 1:
            try:
                potential_filepath = pathlib.Path(general_basic_cheat_codes.strip())
                if potential_filepath.is_absolute():
                    with open(potential_filepath, encoding='utf-8') as f:
                        general_basic_cheat_codes = f.read()
                    general_cheat_codes_filepath = potential_filepath
            except Exception:
                pass

        if general_basic_cheat_codes:
            general_cheat_codes_key = (general_cheat_codes_modname, general_cheat_codes_filepath)
            cheat_codes_text_by_mod[general_cheat_codes_key] = general_basic_cheat_codes

    if cheat_codes_text_by_mod:
        patch_cheat_codes(args, cheat_codes_text_by_mod, dol_path)

    # ...and also Gecko cheat codes to be injected with GeckoLoader.
    if args.gecko_cheat_codes and general_gecko_cheat_codes:
        # If there is a single line, it can potentially be a filepath to a plain-text file.
        if len(general_gecko_cheat_codes.strip().splitlines()) == 1:
            try:
                potential_filepath = pathlib.Path(general_gecko_cheat_codes.strip())
                if potential_filepath.is_absolute():
                    general_gecko_cheat_codes = potential_filepath.read_text(encoding='utf-8')
            except Exception:
                pass

        if general_gecko_cheat_codes:
            inject_gecko_cheat_codes(general_gecko_cheat_codes, dol_path)

    initial_page_number = max(1, args.initial_page_number or 0)

    audio_track_data = gather_audio_file_indices(
        iso_tmp_dir,
        alternative_audio_data,
        matching_audio_override_data,
    )

    code_patcher.patch_dol_file(
        iso_tmp_dir,
        game_id,
        args,
        initial_page_number,
        bool(args.use_alternative_buttons),
        replaces_data,
        minimap_data,
        course_author_names,
        tilt_setting_data,
        audio_track_data,
        battle_stages_enabled,
        bool(args.remove_movie_trailer),
        bool(args.extender_cup),
        bool(args.type_specific_item_boxes),
        bool(args.customizable_falling_stars),
        bool(args.sectioned_courses),
        bool(args.tilting_courses),
        bool(args.bouncy_terrain_type),
        dol_path,
        log,
        bool(args.debug_output),
    )

    if replaces_data:
        for language in LANGUAGES:
            scenedata_dirpath = os.path.join(iso_tmp_dir, 'files', 'SceneData', language)
            if not os.path.isdir(scenedata_dirpath):
                continue
            for blo_path in (
                os.path.join(scenedata_dirpath, 'courseselect', 'scrn', 'courseselect_under.blo'),
                os.path.join(scenedata_dirpath, 'mapselect', 'scrn', 'selectmaplayout.blo'),
                os.path.join(scenedata_dirpath, 'lanplay', 'scrn', 'lanselectmode.blo'),
            ):
                log.info(f'Patching BLO file ("{blo_path}")...')
                code_patcher.patch_bti_filenames_in_blo_file(
                    game_id,
                    battle_stages_enabled,
                    blo_path,
                )

    if args.extended_memory:
        # The simulated memory size in the disk information header needs to be updated to the new
        # value. See http://hitmen.c02.at/files/yagcd/yagcd/chap13.html.
        # NOTE: The change in the `bi2.bin` file doesn't seem to be required. For correctness, and
        # in case it becomes relevant in the future, it will be updated regardless.
        ORIGINAL_SIMULATED_MEMORY_SIZE = 24 * 1024 * 1024
        EXTENDED_SIMULATED_MEMORY_SIZE = 32 * 1024 * 1024
        log.info(
            'Simulated memory size will be extended from {} MiB to {} MiB...'.format(
                ORIGINAL_SIMULATED_MEMORY_SIZE // 1024 // 1024,
                EXTENDED_SIMULATED_MEMORY_SIZE // 1024 // 1024,
            ),
        )
        with open(bi2_path, 'r+b') as f:
            f.seek(0x04)
            f.write(struct.pack('>L', EXTENDED_SIMULATED_MEMORY_SIZE))

        # In the DOL file, a heap needs to be extended from 6656 KiB to 10752 KiB. This value is
        # hardcoded in `SequenceApp::__ct()` (at `0x801d93c4` in the NTSC version) to `0x00680000`,
        # and will be changed to `0x00C80000`. The instruction is:
        #
        #   801d93dc 3c 80 00 68     lis        r4,0x68
        #
        # The instruction is pretty specific, and is unique in the instruction set (including the
        # debug build), so it can be replaced safely (assuming that the input DOL file is unedited).
        #
        # The instruction in the PAL version varies slightly. `SequenceApp::__ct()` is located at
        # `0x801d93a4`, which was found by searching for functions that look like the decompiled
        # function in Ghidra of the NTSC version (basically, sorting by number of instructions in
        # the **Functions** view, and comparing the decompiled source of functions of similar size).
        # In this case, the heap size is hardcoded to 6525 KiB (`0x0065F400`):
        #
        #   801d93b0 3c c0 00 66     lis        r6,0x66
        #   801d93b4 90 01 00 14     stw        r0,local_res4(r1)
        #   801d93b8 38 a4 0e d8     addi       r5=>s_Sequence_80340ed8,r4,0xed8      = "Sequence"
        #   801d93bc 38 86 f4 00     subi       r4,r6,0xc00
        #
        # Note that the value in PAL is set in two instructions. Only the first one will need to be
        # modified, though.
        ORIGINAL_HEAP_SIZE = 0x00680000 if game_id != 'GM4P01' else 0x0065F400
        EXTENDED_HEAP_SIZE = ORIGINAL_HEAP_SIZE + 0x00600000
        log.info(
            'Heap memory size will be extended from {} KiB to {} KiB...'.format(
                ORIGINAL_HEAP_SIZE // 1024,
                EXTENDED_HEAP_SIZE // 1024,
            ),
        )
        if game_id != 'GM4P01':
            ORIGINAL_HEAP_SIZE_INSTRUCTION = bytes((0x3C, 0x80, 0x00, 0x68))
            EXTENDED_HEAP_SIZE_INSTRUCTION = bytes((0x3C, 0x80, 0x00, 0xC8))
        else:
            ORIGINAL_HEAP_SIZE_INSTRUCTION = bytes((0x3C, 0xC0, 0x00, 0x66))
            EXTENDED_HEAP_SIZE_INSTRUCTION = bytes((0x3C, 0xC0, 0x00, 0xC6))
        with open(dol_path, 'rb') as f:
            data = f.read()
        assert data.count(ORIGINAL_HEAP_SIZE_INSTRUCTION) == 1
        offset = data.find(ORIGINAL_HEAP_SIZE_INSTRUCTION)
        with open(dol_path, 'r+b') as f:
            f.seek(offset)
            f.write(EXTENDED_HEAP_SIZE_INSTRUCTION)

        # NOTE: After this change, it will be mandatory to increase the emulated memory size in
        # Dolphin to 32 MiB, or else the game will crash to a green screen.

    if not args.skip_minimap_transforms_removal:
        # The game has some logic for modifying the scale and position of the minimaps. This logic
        # uses hardcoded float values for each course, and for each layout (1P, 2P, and 3P/4P).
        # Obviously, the hardcoded float values will not suit all custom race tracks.
        #
        # The float values live in static memory, and it's uncertain from which places these values
        # are referenced; they cannot be changed. The MKDD Track Patcher modifies the `lfs`
        # instructions that load the float values to pick and choose some of the smaller values
        # among the available float values that are hardcoded in the static memory. This is tedious
        # work that we'd have to do implement with codes patches, and there is no guarantee that
        # other arbitrary numbers will be better (or worse) numbers.
        #
        # For the MKDD Extender, instead of replacing the `lfs` instructions, the setter functions
        # that store the values (`Race2DParam::setX()`, `Race2DParam::setY()`, and
        # `Race2DParam::setS()`) will be incapacitated (no-op). According to Ghidra, functions are
        # only used from `Race2D::__ct()`, and only for the purpose of setting the float values for
        # the minimap transforms.
        #
        # Luckily, the functions only have two instructions (`stfs` and `blr`), and match in all
        # regions. The first instruction will be turned into a no-op.

        FUNCTIONS_INSTRUCTIONS = bytes(
            (
                0xD0,
                0x23,
                0x00,
                0x14,
                0x4E,
                0x80,
                0x00,
                0x20,
                0xD0,
                0x23,
                0x00,
                0x10,
                0x4E,
                0x80,
                0x00,
                0x20,
                0xD0,
                0x23,
                0x00,
                0x0C,
                0x4E,
                0x80,
                0x00,
                0x20,
            ),
        )

        NEW_FUNCTIONS_INSTRUCTIONS = bytes(
            (
                0x60,
                0x00,
                0x00,
                0x00,
                0x4E,
                0x80,
                0x00,
                0x20,
                0x60,
                0x00,
                0x00,
                0x00,
                0x4E,
                0x80,
                0x00,
                0x20,
                0x60,
                0x00,
                0x00,
                0x00,
                0x4E,
                0x80,
                0x00,
                0x20,
            ),
        )

        log.info('Removing minimap transforms...')

        with open(dol_path, 'rb') as f:
            data = f.read()

        functions_offset = data.find(FUNCTIONS_INSTRUCTIONS)
        if functions_offset < 0:
            msg = (
                'Unable to locate minimap transforms functions in DOL file. Re-run with '
                '--skip-minimap-transforms-removal to proceed.'
            )
            raise MKDDExtenderError(msg)

        with open(dol_path, 'r+b') as f:
            f.seek(functions_offset)
            f.write(NEW_FUNCTIONS_INSTRUCTIONS)


def write_description_file(
    args: argparse.Namespace,
    added_course_names: list[str],
    added_author_names: list[str],
    battle_stages_enabled: bool,
    iso_tmp_dir: str,
) -> None:
    lines = []

    lines.append('# MKDD Extender - Description File')
    lines.append('')
    lines.append('```')
    lines.append(f'Application version:  {__version__}')
    timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
    lines.append(f'Creation time:        {timestamp}')
    lines.append('```')
    lines.append('')

    lines.append('## Options')
    lines.append('')
    option_lines = []
    for group_options in OPTIONAL_ARGUMENTS.values():
        for option_label, option_type, _option_help in group_options:
            if option_label == '---':
                continue
            option_member_name = option_label_as_variable_name(option_label)
            option_value = getattr(args, option_member_name)
            option_as_argument = option_label_as_argument_name(option_label)
            if option_type is bool and option_value:
                option_lines.append(f'- `{option_as_argument}`')
            if option_type is int and option_value:
                option_lines.append(f'-  `{option_as_argument}={option_value}`')
    if option_lines:
        lines.extend(option_lines)
    else:
        lines.append('Default options.')
    lines.append('')

    lines.append('## Custom Courses')
    lines.append('')

    page_course_count = RACE_AND_BATTLE_COURSE_COUNT if battle_stages_enabled else RACE_TRACK_COUNT
    extra_page_count = len(added_course_names) // page_course_count
    for page in range(extra_page_count):
        if page != 0:
            lines.append('')
        lines.append(f'### Page {page + 2}/{extra_page_count + 1}')
        for i in range(page_course_count):
            if i % 4 == 0 and i < RACE_TRACK_COUNT:
                lines.append('')
                lines.append(f'#### {CUP_NAMES[i // 4]}')
                lines.append('')
            elif i == RACE_TRACK_COUNT:
                lines.append('')
                lines.append('#### Battle Stages')
                lines.append('')
            lines.append(
                f'- {added_course_names[page * page_course_count + i]} '
                f'(by {added_author_names[page * page_course_count + i]})',
            )

    description_filepath = os.path.join(iso_tmp_dir, 'files', 'DESCRIPTION.md')
    with open(description_filepath, 'w', encoding='utf-8') as f:
        f.writelines(f'{line}\n' for line in lines)


_COMMON_REGIONBASED_CHEAT_CODES_NODE = """\
---

**IMPORTANT**: Cheat codes are developed for specific versions of the game, named after the region
where the game was originally released:

- NTSC-U
- PAL
- NTSC-J
- NTSC-U (Debug)

It is paramount not to mix cheat codes between versions. If the wrong cheat codes were specified for
a mismatched version, the game will likely behave erratically or crash at a random point.

For convenience, each region has its own dedicated field. This allows the user to safely swap the
input ISO file with one of a different region without risking a catastrophic mismatch.
"""

OPTIONAL_ARGUMENTS = {
    'General Options': (
        (
            'Skip Banner',
            bool,
            'If specified, the BNR file will be left untouched.\n\n'
            'By default, the banner image is replaced with a custom bitmap, and "Extended!!" is '
            'appended to the game title.',
        ),
        (
            'Skip Menu Titles',
            bool,
            'If specified, menu titles will be left untouched.\n\n'
            'By default, the menu titles in the **SELECT COURSE** and **SELECT CUP** screens are '
            'modified to include an icon that shows the controls to switch between course pages.',
        ),
        (
            'Skip Cup Names',
            bool,
            'If specified, cup names will be left untouched.\n\n'
            'By default, cup names are modified to include a text containing the currently '
            'selected page number, as well as the total page count.',
        ),
        (
            'Skip Course And Author Names Overlay',
            bool,
            'If specified, the course and author names overlay will not be shown in the game.\n\n'
            'By default, the names of the added custom courses and the name of their respective '
            'author will be shown before the race or battle starts.',
        ),
        (
            'Skip Minimap Transforms Removal',
            bool,
            'If specified, minimap transforms will be left untouched.\n\n'
            'By default, minimap transforms are removed.\n\n'
            'These transforms, that depend on hardcoded float values, are used in the game to make '
            'the minimaps in the stock courses look larger and better aligned. However, custom '
            'race tracks will rarely benefit from these specialized transforms; preserving these '
            'transforms will likely make some minimaps in custom race tracks be cut off screen.',
        ),
        (
            'Skip Course Cheat Codes',
            bool,
            'If specified, cheat codes in custom courses will _not_ be baked into the DOL file.',
        ),
        (
            'Add Description File',
            bool,
            'If specified, a plain text file (`DESCRIPTION.md`) containing the description of the '
            'extended game will be written to the `files` directory in the ISO image.\n\n'
            'The description file includes the application version, the creation time, the options '
            'that were used to generate the ISO image, and the name of added custom courses.',
        ),
        (
            'Initial Page Number',
            ('choices', list(range(1, MAX_PAGES + 1)), 1),
            'Specifies the course page that will be selected from the start. Default is `1`: the '
            'page containing the stock courses in the input ISO file.',
        ),
        (
            'Also Randomize Course Page',
            bool,
            'If enabled, also the course page will be randomized when the player uses the in-game '
            '`L+R` button combination in-game to select a race track or battle stage randomly.'
            '\n\n'
            'This also applies to the **RANDOM** course order in LAN mode.',
        ),
        (
            'Reset Course Page On Title Screen',
            bool,
            'If enabled, the course page will be reset to the initial page number when the title '
            'screen is entered.\n\n'
            'This is largely intended to mitigate desyncs in LAN mode: the title screen becomes a '
            'synchronization point where all consoles switch to the same course page '
            'automatically.',
        ),
        (
            'Reset Course Page On LAN Initialization',
            bool,
            'If enabled, the course page will be reset to the initial page number when a LAN '
            'session is about to start.\n\n'
            'This is largely intended to mitigate desyncs in LAN mode: the connection '
            'initialization becomes a synchronization point where all consoles switch to the same '
            'course page automatically.',
        ),
        (
            'Use Alternative Buttons',
            bool,
            'By default, `D-pad Up` and `D-pad Down` are used to switch course pages in the game. '
            'If this option is enabled, then `Y` and `X` will be used instead.\n\n'
            'The use of `Y` and `X` permits automatic synchronization of course pages in LAN mode: '
            'only the host needs to switch pages; the rest of the consoles will switch '
            'automatically.',
        ),
        (
            'Remove Movie Trailer',
            bool,
            'If enabled, the game trailer will be removed from the ISO file. The trailer is '
            'normally played when the game is first booted, or when the game is idling in the '
            'title screen.'
            '\n\n'
            'This option can be used to reduce the ISO file size by `73 MiB` in NTSC-U and NTSC-J, '
            'or by `133 MiB` in PAL, as it includes an extra variant for 50 Hz mode.',
        ),
    ),
    'Audio Options': (
        (
            'Sample Rate',
            int,
            'If set (in Hz), custom audio tracks that have a greater sample rate than the provided '
            'value will be downsampled. This can be used to reduce the size of the ISO image '
            'notably. Stock courses use 32000 Hz.',
        ),
        (
            'Use Auxiliary Audio Track',
            bool,
            'If specified, audio files of the custom race tracks that provide the '
            '`auxiliary_audio_track` field in their `trackinfo.ini` file will be excluded from the '
            'ISO image. Instead, the audio track of the defined retail course will be used. This '
            'can be used to reduce the size of the ISO image.',
        ),
        (
            'Use Replacee Audio Track',
            bool,
            'If specified, all custom audio tracks will be disregarded from the ISO image. '
            'Instead, the audio track of the retail course defined by the `replaces` field in the '
            '`trackinfo.ini` file will be used. If the `auxiliary_audio_track` field is defined, '
            'its value will be used instead. This can be used to reduce the size of the ISO image.',
        ),
        (
            'Mix to Mono',
            bool,
            'If enabled, custom audio tracks will be mixed into mono audio.\n\n'
            'Although this reduces the size of the ISO image considerably, the game will only play '
            'mono AST files on the left speaker. As a workaround, the in-game **SOUND** option can '
            'be switched to `MONO`.',
        ),
    ),
    'Code Patches': (
        (
            'Extender Cup',
            bool,
            'If enabled, the All-Cup Tour will be replaced with the Extender Cup, which features '
            'all the courses included in all the configured course pages.'
            '\n\n'
            'In LAN mode, also the **ALL COURSES** / **ALL STAGES** course orders will cycle '
            'through all the available course pages.',
        ),
        (
            'LAN Choose Character and Kart',
            bool,
            'If enabled, the LAN Choose Character & Kart code patch will be added to the game, '
            'allowing character and kart selection in LAN mode.\n\n'
            'Since version v1.1, there is a counter that shows the number of ready karts out of '
            'all participating karts. The host can force the Character Selection screen to be '
            'exited by holding `B`. Finally, the LAN entry screen is skipped for subsequent '
            'races/battles. v1.2 adds course and stage selection menus.\n\n'
            'Code patch version: v1.2',
        ),
        (
            'Idle Autopilot',
            bool,
            'If enabled, the Idle Autopilot code patch will be added to the game, which will turn '
            'autopilot on for players that have been inactive for 10 seconds.',
        ),
        ('---', None, None),
        (
            'Code Patching Mode',
            ('choices', ('Automatic', 'Manual'), 'Automatic'),
            'If set to `Automatic` (default), code patches that are needed by at least one of the '
            'configured custom courses will be automatically enabled. If set to `Manual`, the user '
            'is to enable the required code patches manually.',
        ),
        (
            'Type-specific Item Boxes',
            bool,
            'If enabled, support for type-specific item boxes will be added to the game.'
            '\n\n'
            'The patch allows custom courses to include item boxes that have been configured for a '
            'specific item type (i.e. players always get the same item type from the item box).',
        ),
        (
            'Customizable Falling Stars',
            bool,
            'If enabled, support for customizable falling stars will be added to the game.'
            '\n\n'
            'The patch allows custom courses to include falling star objects that have been '
            'configured with a custom item type, a custom drop rate, or a custom particles '
            'visibility.',
        ),
        (
            'Sectioned Courses',
            bool,
            'If enabled, support for sectioned courses will be added to the game.'
            '\n\n'
            'The patch allows custom race tracks to include Lap Checkpoints, checkpoints that have '
            'a parameter set that causes the corresponding sector to automatically increment '
            'a lap when passed. This allows for more flexible single-lap courses '
            'or courses with multiple routes for laps.',
        ),
        (
            'Tilting Courses',
            bool,
            'If enabled, general support for tilting courses will be added to the game.'
            '\n\n'
            'The patch allows custom courses to set the tilt setting in the BOL header (located at '
            '`0x04`) to "entire course" (value `0x02`) to receive the same handling that '
            'Tilt-A-Kart receives.'
            '\n\n'
            'The BMD and BCO models in Tilt-A-Kart are placed at height `0`, whereas the objects '
            'in the BOL file have a base height of `10000` units. Custom courses that use the tilt '
            'functionality should follow the same structure; the game will apply the 10000 offset '
            "to the models' geometry after the tilt rotation is applied.",
        ),
        (
            'Bouncy Terrain Type',
            bool,
            'If enabled, a new terrain type that causes karts to rebound off the ground will be '
            'added to the game.'
            '\n\n'
            'More information about this terrain type, including instructions on how to add it '
            'to a custom course, can be found at the following locations:'
            '\n\n'
            '- [Bouncy Terrain Type](https://lance-o.github.io/extended_terrain_types/'
            'bouncy_terrain_type/BOUNCY_TERRAIN_TYPE.html)\n'
            '- [Extended Terrain Types](https://github.com/lance-o/extended_terrain_types)\n',
        ),
    ),
    'General Cheat Codes': (
        (
            'Basic Cheat Codes',
            bool,
            'If enabled, the configured _basic_ cheat codes (see region-specific options '
            'underneath) will be baked into the output ISO file.'
            '\n\n'
            'In this modality, unlike in the **Gecko Cheat Codes** modality, no cheat code handler '
            'will be installed in the game, limiting the supported cheat code types to a reduced '
            'subset of the Action Replay / Gecko feature set. The supported cheat code types are:'
            '\n\n'
            '- `00______ ________` 8-bit write and fill (only single-byte writes)\n'
            '- `02______ ________` 16-bit write and fill\n'
            '- `04______ ________` 32-bit write\n'
            '- `06______ ________` String write\n'
            '\n\n'
            'The encrypted `____-____-_____` form that is commonly used in Action Replay codes is '
            'not supported.'
            '\n\n'
            'Lines that do no start with an alphanumeric character will be ignored (e.g. lines '
            'starting with `$`, `*`, or `[...]`).'
            '\n\n'
            'Here is an example with a couple of cheat codes for the NTSC-U region to demonstrate '
            'how these options can be set:'
            '\n\n'
            '```\n'
            '$Invisible Karts\n'
            '041908B4 4E800020\n'
            '\n'
            '$Red Shells Bounce Off Walls [Ralf]\n'
            '04355C38 80218A90\n'
            '```\n'
            '\n\n'
            'Alternatively, if the value for these options is set to a single line that contains a '
            'filepath in the file system, the content of the file will be loaded when cheat codes '
            'are applied.'
            '\n\n'
            '**IMPORTANT:** Cheat codes are often developed with the assumption that a code '
            'handler will be installed in the game. For rich cheat codes that require the presence '
            'of a code handler, use the **Gecko Cheat Codes** modality.'
            '\n\n'
            f'{_COMMON_REGIONBASED_CHEAT_CODES_NODE}',
        ),
        ('NTSC-U Basic Cheat Codes', ('cheatcodes',), None),
        ('PAL Basic Cheat Codes', ('cheatcodes',), None),
        ('NTSC-J Basic Cheat Codes', ('cheatcodes',), None),
        ('NTSC-U (Debug) Basic Cheat Codes', ('cheatcodes',), None),
        ('---', None, None),
        (
            'Gecko Cheat Codes',
            bool,
            'If enabled, the configured Gecko cheat codes (see region-specific options underneath) '
            'will be injected into the output ISO file.'
            '\n\n'
            'In this modality, unlike with the **Basic Cheat Codes** modality, a code handler will '
            'be installed in the game, allowing for fully-featured Gecko cheat codes.'
            '\n\n'
            'MKDD Extender uses <a href="https://github.com/JoshuaMKW/GeckoLoader">GeckoLoader</a> '
            'for injecting the Gecko cheat codes.'
            '\n\n'
            'Lines that do no start with an alphanumeric character will be ignored (e.g. lines '
            'starting with `$`, `*`, or `[...]`).'
            '\n\n'
            'Here is an example with one Gecko cheat code for the NTSC-U region to demonstrate how '
            'these options can be set:'
            '\n\n'
            '```\n'
            '$Low Gravity [Ralf]\n'
            'C2252098 00000002\n'
            '3C803F74 9082D5A8\n'
            '3C800040 00000000\n'
            'C2252180 00000002\n'
            '3C803FA0 9082D5A8\n'
            '881F0249 00000000\n'
            '203D1B48 3F7FF972\n'
            '043D1B48 3FA00000\n'
            'E2000001 80008000\n'
            '```\n'
            '\n\n'
            'Alternatively, if the value for these options is set to a single line that contains a '
            'filepath in the file system, the content of the file will be loaded when cheat codes '
            'are applied.'
            '\n\n'
            '**NOTE:** For basic cheat codes that do not require a code handler to function, it is '
            'recommended to use the **Basic Cheat Codes** modality, as it is a less invasive '
            'approach that is less likely to cause issues in-game.'
            '\n\n'
            f'{_COMMON_REGIONBASED_CHEAT_CODES_NODE}',
        ),
        ('NTSC-U Gecko Cheat Codes', ('cheatcodes',), None),
        ('PAL Gecko Cheat Codes', ('cheatcodes',), None),
        ('NTSC-J Gecko Cheat Codes', ('cheatcodes',), None),
        ('NTSC-U (Debug) Gecko Cheat Codes', ('cheatcodes',), None),
    ),
    'Expert Options': (
        (
            'Extended Memory',
            bool,
            'If specified, the simulated memory size in the ISO image will be extended from 24 MiB '
            'to 32 MiB. This permits a greater heap size in the game, which is incremented too '
            'from 6656 KiB to 12800 KiB (or from 6525 KiB to 12669 KiB in the PAL version), '
            'allowing certain files to grow larger without causing crashes.'
            '\n\n'
            'By default, preview and label images are downscaled due to limited space in the '
            '`courseselect.arc` and `mapselect.arc` files. When `--extended-memory` is provided, '
            'the full, original image size is used.'
            '\n\n'
            'IMPORTANT: The resulting ISO image will only work in Dolphin, and it is mandatory to '
            'also extend the emulated memory size to 32 MiB. See **Config > Advanced > Memory '
            'Override** in Dolphin. Failing to enable the emulated memory size in Dolphin will '
            'make the game crash to a green screen.',
        ),
        (
            'Debug Output',
            bool,
            'If specified, extra debug information (e.g. preprocessor, compiler, and linker '
            'output) will be printed to the terminal/console.',
        ),
        (
            'Pre-patching Script',
            (
                'filepath',
                {
                    'title': 'Select Python script',
                    'filter': '*.py',
                },
            ),
            'This is the filepath to a Python script that will be executed immediately after the '
            'input ISO image has been unpacked. It allows users to perform some pre-patching '
            'operations (e.g. replacing images or any other arbitrary file) before MKDD Extender '
            'applies custom courses or injects code patches.'
            '\n\n'
            "The script will be evaluated in the context of MKDD Extender's main program: regular "
            'Python code can be used, and the same modules and local variables that are available '
            'to MKDD Extender will be available to the user. `globals()` and `locals()` can be '
            'used in the script to inspect what globals and locals are available; some of the most '
            'relevant modules and variables would be:'
            '\n\n'
            '- `rarc`: A Python module to unpack and pack RARC archives.\n'
            '- `iso_tmp_dir`: Path to the directory that holds the unpacked ISO image.\n'
            '- `game_id`: The game ID of the input ISO image.\n',
        ),
        (
            'Post-patching Script',
            (
                'filepath',
                {
                    'title': 'Select Python script',
                    'filter': '*.py',
                },
            ),
            'This is the filepath to a Python script that will be executed after MKDD Extender has '
            'finished applying custom courses and injected code patches. It allows users to '
            'perform some post-patching operations (e.g. replacing images or any other arbitrary '
            'file) before the final ISO image is packaged.'
            '\n\n'
            "The script will be evaluated in the context of MKDD Extender's main program: regular "
            'Python code can be used, and the same modules and local variables that are available '
            'to MKDD Extender will be available to the user. `globals()` and `locals()` can be '
            'used in the script to inspect what globals and locals are available; some of the most '
            'relevant modules and variables would be:'
            '\n\n'
            '- `rarc`: A Python module to unpack and pack RARC archives.\n'
            '- `iso_tmp_dir`: Path to the directory that holds the unpacked ISO image.\n'
            '- `game_id`: The game ID of the input ISO image.\n',
        ),
    ),
    'Dangerous Options': (
        (
            'Skip DOL Checksum Check',
            bool,
            'If specified, unrecognized checksums of the DOL file will not fail the program. '
            'Unexpected errors or misbehavior may occur when a non-retail DOL file is encountered.',
        ),
        (
            'Skip Filesize Check',
            bool,
            'If specified, no filesize check will be performed. It is known that certain files '
            'need to remain under a specific size (e.g. `courseselect.arc`), and unexpected '
            'crashes can occur when the limits are exceeded.',
        ),
        (
            'Skip Code Patches Check',
            bool,
            'If specified, missing code patches will not fail the program. Custom courses that '
            'rely on the missing code patches may present unexpected behavior, or crash the game.',
        ),
        (
            'Skip Cheat Codes Conflict Check',
            bool,
            'If specified, conflicts between cheat codes from different custom courses will not '
            'fail the program.\n\n'
            'A cheat code conflict can occur when one or more cheat codes attempt to write '
            'different values to the same memory address.\n\n'
            'Custom courses that rely on the conflicting cheat codes may present unexpected '
            'behavior, or crash the game.',
        ),
    ),
}

OPTIONAL_ARGUMENTS_ENABLED_BY = {
    'Type-specific Item Boxes': ('Code Patching Mode', 'Manual'),
    'Customizable Falling Stars': ('Code Patching Mode', 'Manual'),
    'Sectioned Courses': ('Code Patching Mode', 'Manual'),
    'Tilting Courses': ('Code Patching Mode', 'Manual'),
    'Bouncy Terrain Type': ('Code Patching Mode', 'Manual'),
    'NTSC-U Basic Cheat Codes': ('Basic Cheat Codes', True),
    'PAL Basic Cheat Codes': ('Basic Cheat Codes', True),
    'NTSC-J Basic Cheat Codes': ('Basic Cheat Codes', True),
    'NTSC-U (Debug) Basic Cheat Codes': ('Basic Cheat Codes', True),
    'NTSC-U Gecko Cheat Codes': ('Gecko Cheat Codes', True),
    'PAL Gecko Cheat Codes': ('Gecko Cheat Codes', True),
    'NTSC-J Gecko Cheat Codes': ('Gecko Cheat Codes', True),
    'NTSC-U (Debug) Gecko Cheat Codes': ('Gecko Cheat Codes', True),
}
"""
List of arguments that are only enabled in the GUI if the named buddy argument is given the
established value.
"""


def option_label_as_argument_name(option_label: str) -> str:
    option_label = option_label.lower()
    return f'--{option_label.replace(" ", "-").replace("(", "").replace(")", "")}'


def option_label_as_variable_name(option_label: str) -> str:
    option_label = option_label.lower()
    return option_label.replace(' ', '_').replace('-', '_').replace('(', '').replace(')', '')


def create_args_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=str, help='Path to the original ISO file.')
    parser.add_argument(
        'tracks',
        type=str,
        help='Path to the directory containing the files for each of the custom courses that will '
        'be added to the game.\n\n'
        'Custom courses must be provided in the MKDD Track Patcher format: either compressed in a '
        'ZIP archive, or as a directory that contains the relevant files for the custom course.\n\n'
        'Each archive name (or directory name) needs to be prefixed with a letter (A, B, C, ..., '
        'I), and a number in the range `[01, 16]` (one-digit numbers padded with a 0).\n\n'
        'The number of custom courses provided must be a multiple of 16: "A01...", "A02...", ..., '
        '"C16...". To also process custom battle stages, the number of items must be a multiple of '
        '22: "A01...", "A02...", ..., "A22...", "B01...", ..., "C22...".',
    )
    parser.add_argument(
        'output',
        type=str,
        help='Path where the modified ISO file will be written.',
    )

    if not windows or not frozen:
        parser.add_argument(
            '--gui',
            action='store_true',
            help='If specified, the application will be launched in GUI mode.\n\n'
            'This argument is provided for discoverability and documentation purposes; when the '
            'application is executed with no arguments, it will be launched in GUI mode by '
            'default.',
        )

    for group_name, group_options in OPTIONAL_ARGUMENTS.items():
        argument_group = parser.add_argument_group(group_name)
        for option_label, option_type, option_help in group_options:
            if option_label == '---':
                continue

            option_as_argument = option_label_as_argument_name(option_label)

            if option_type is bool:
                argument_group.add_argument(
                    option_as_argument,
                    action='store_true',
                    help=option_help,
                )

            if option_type is int:
                argument_group.add_argument(option_as_argument, type=int, help=option_help)

            if isinstance(option_type, tuple):
                option_type, *rest = option_type

                if option_type == 'choices':
                    option_values, default_value = rest
                    argument_group.add_argument(
                        option_as_argument,
                        type=type(default_value),
                        default=default_value,
                        choices=option_values,
                        help=option_help,
                    )

                elif option_type == 'cheatcodes':
                    argument_group.add_argument(
                        option_as_argument,
                        type=str,
                        default='',
                        help=option_help,
                    )

    return parser


def extend_game(args: argparse.Namespace, raise_if_canceled: callable = lambda: None) -> None:
    start_time = time.monotonic()

    if not args.input:
        msg = 'Path to the input ISO file cannot be empty.'
        raise MKDDExtenderError(msg)
    if not args.output:
        msg = 'Path to the output ISO file cannot be empty.'
        raise MKDDExtenderError(msg)

    if args.input == args.output:
        msg = 'Paths to the input and output ISO files must be different.'
        raise MKDDExtenderError(msg)

    if isinstance(args.tracks, str):
        paths = tuple(os.path.join(args.tracks, p) for p in sorted(os.listdir(args.tracks)))
        tracks_is_dir = True
    elif isinstance(args.tracks, collections.abc.Sequence):
        if (len(args.tracks) % RACE_TRACK_COUNT != 0) and (
            len(args.tracks) % RACE_AND_BATTLE_COURSE_COUNT != 0
        ):
            msg = (
                f'Number of items in the `tracks` argument not a multiple of {RACE_TRACK_COUNT} or '
                f'{RACE_AND_BATTLE_COURSE_COUNT}: {args.tracks}'
            )
            raise MKDDExtenderError(msg)
        paths = args.tracks
        tracks_is_dir = False
    else:
        msg = 'Unexpected value in `tracks` argument.'
        raise MKDDExtenderError(msg)

    # Reset the options that are not relevant when there are no custom courses in the list.
    if not paths:
        log.info('No custom course has been configured.')
        args.initial_page_number = 1
        args.reset_course_page_on_title_screen = False
        args.reset_course_page_on_lan_initialization = False
        args.extender_cup = False
        args.skip_cup_names = True
        args.skip_menu_titles = True
        args.skip_minimap_transforms_removal = True

    with tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX) as iso_tmp_dir:
        # Extract the ISO file entirely for now. In the future, only extracting the files that need
        # to be read might be ideal performance-wise.
        log.info(f'Extracting "{args.input}" image to "{iso_tmp_dir}"...')
        gcm_file = gcm.GCM(args.input)
        try:
            gcm_file.read_entire_disc()
        except Exception as e:
            msg = f'Unable to read input ISO image: {e!s}'
            raise MKDDExtenderError(msg) from e
        if os.path.join('files', 'Cours0') in gcm_file.dirs_by_path:
            msg = 'The input ISO image appears to have been extended already.'
            raise MKDDExtenderError(msg)
        files_extracted = 0
        for _filepath, files_done in gcm_file.export_disc_to_folder_with_changed_files(iso_tmp_dir):
            if files_done > 0:
                files_extracted = files_done
        log.info(f'Image extracted ({files_extracted} files).')

        raise_if_canceled()

        game_id = get_game_id(iso_tmp_dir)
        log.info(f'Detected game ID: {game_id}')

        raise_if_canceled()

        if args.pre_patching_script:
            log.info(f'Executing "{args.pre_patching_script}" pre-patching script...')
            execute_script(
                args.pre_patching_script,
                {
                    'all_locals': locals(),
                    'args': args,
                    'iso_tmp_dir': iso_tmp_dir,
                    'game_id': game_id,
                },
            )

        raise_if_canceled()

        # Verify whether the DOL file is authentic or has been externally modified already.
        verify_dol_checksum(args, iso_tmp_dir)

        raise_if_canceled()

        # To determine which have been added, build the initial list now.
        log.info('Building initial file list...')
        initial_file_list = build_file_list(iso_tmp_dir)
        log.info(f'File list built ({len(initial_file_list)} entries).')

        raise_if_canceled()

        # Extract the relevant RARC files that will be modified.
        log.info('Extracting RARC files...')
        RARC_FILENAMES = ('courseselect.arc', 'LANPlay.arc', 'mapselect.arc', 'titleline.arc')
        files_dirpath = os.path.join(iso_tmp_dir, 'files')
        scenedata_dirpath = os.path.join(files_dirpath, 'SceneData')
        scenedata_filenames = os.listdir(scenedata_dirpath)
        rarc_extracted = 0
        for language in LANGUAGES:
            if language not in scenedata_filenames:
                continue
            for filename in RARC_FILENAMES:
                filepath = os.path.join(scenedata_dirpath, language, filename)
                rarc.extract(filepath, os.path.dirname(filepath))
                rarc_extracted += 1
                raise_if_canceled()
        if args.extender_cup:
            cup2d_filepath = os.path.join(scenedata_dirpath, 'cup2d.arc')
            rarc.extract(cup2d_filepath, scenedata_dirpath)
            rarc_extracted += 1
            raise_if_canceled()
            mram_filepath = os.path.join(files_dirpath, 'MRAM.arc')
            rarc.extract(mram_filepath, files_dirpath)
            rarc_extracted += 1
            raise_if_canceled()
            mram_dirpath = os.path.join(files_dirpath, 'mram')
            race2d_filepath = os.path.join(mram_dirpath, 'race2d.arc')
            rarc.extract(race2d_filepath, mram_dirpath)
            rarc_extracted += 1
            raise_if_canceled()
            awarddata_dirpath = os.path.join(files_dirpath, 'AwardData')
            award_alltour_filepath = os.path.join(awarddata_dirpath, 'Award_AllTour.arc')
            rarc.extract(award_alltour_filepath, awarddata_dirpath)
            rarc_extracted += 1
            raise_if_canceled()
            mram_locale_dirpath = os.path.join(files_dirpath, 'MRAM_Locale')
            mram_locale_filenames = os.listdir(mram_locale_dirpath)
            for language in LANGUAGES:
                if language not in mram_locale_filenames:
                    continue
                filepath = os.path.join(mram_locale_dirpath, language, 'MRAMLoc.arc')
                rarc.extract(filepath, os.path.dirname(filepath))
                rarc_extracted += 1
                raise_if_canceled()
        log.info(f'{rarc_extracted} files extracted.')

        raise_if_canceled()

        if not args.skip_banner:
            patch_bnr_file(iso_tmp_dir)

        raise_if_canceled()

        (
            replaces_data,
            minimap_data,
            cheat_codes_data,
            tilt_setting_data,
            alternative_audio_data,
            matching_audio_override_data,
            added_course_names,
            added_author_names,
            battle_stages_enabled,
        ) = meld_courses(args, paths, tracks_is_dir, raise_if_canceled, iso_tmp_dir)

        course_author_names = tuple(zip(added_course_names, added_author_names, strict=True))

        raise_if_canceled()

        if paths:
            if not args.skip_menu_titles:
                patch_title_lines(
                    bool(args.use_alternative_buttons),
                    battle_stages_enabled,
                    iso_tmp_dir,
                )

            raise_if_canceled()

            page_count = (
                len(added_course_names)
                // (RACE_AND_BATTLE_COURSE_COUNT if battle_stages_enabled else RACE_TRACK_COUNT)
                + 1
            )
            patch_cup_names(args, page_count, iso_tmp_dir)

            raise_if_canceled()

        patch_dol_file(
            args,
            replaces_data,
            minimap_data,
            cheat_codes_data,
            course_author_names,
            tilt_setting_data,
            alternative_audio_data,
            matching_audio_override_data,
            battle_stages_enabled,
            iso_tmp_dir,
            game_id,
        )

        raise_if_canceled()

        # Re-pack RARC files, and erase directories.
        log.info('Packing RARC files...')
        rarc_packed = 0
        if args.extender_cup:
            for language in LANGUAGES:
                if language not in mram_locale_filenames:
                    continue
                filepath = os.path.join(mram_locale_dirpath, language, 'MRAMLoc.arc')
                dirpath = os.path.join(mram_locale_dirpath, language, 'mramloc')
                rarc.pack(dirpath, filepath)
                shutil.rmtree(dirpath)
                rarc_packed += 1
                raise_if_canceled()
            award_alltour_dirpath = os.path.join(awarddata_dirpath, 'award_alltour')
            rarc.pack(award_alltour_dirpath, award_alltour_filepath)
            shutil.rmtree(award_alltour_dirpath)
            rarc_packed += 1
            raise_if_canceled()
            race2d_dirpath = os.path.join(mram_dirpath, 'mram_race2d')
            rarc.pack(race2d_dirpath, race2d_filepath)
            shutil.rmtree(race2d_dirpath)
            rarc_packed += 1
            raise_if_canceled()
            rarc.pack(mram_dirpath, mram_filepath)
            shutil.rmtree(mram_dirpath)
            rarc_packed += 1
            raise_if_canceled()
            cup2d_dirpath = os.path.join(scenedata_dirpath, 'cup2d')
            rarc.pack(cup2d_dirpath, cup2d_filepath)
            shutil.rmtree(cup2d_dirpath)
            rarc_packed += 1
            raise_if_canceled()
        for language in LANGUAGES:
            if language not in scenedata_filenames:
                continue
            for filename in RARC_FILENAMES:
                filepath = os.path.join(scenedata_dirpath, language, filename)
                dirname = os.path.splitext(filename)[0].lower()
                dirpath = os.path.join(scenedata_dirpath, language, dirname)
                rarc.pack(dirpath, filepath)
                shutil.rmtree(dirpath)
                rarc_packed += 1
                raise_if_canceled()
        log.info(f'{rarc_packed} files packed.')

        raise_if_canceled()

        # Verify that the `courseselect.arc` and `mapselect.arc` files haven't grown too large.
        # These two files are loaded by the game at the same time, even before knowing whether the
        # player will choose one mode or the other, so the combined sizes cannot be exceeded.
        for language in LANGUAGES:
            if language not in scenedata_filenames:
                continue
            filepaths = (
                os.path.join(scenedata_dirpath, language, 'courseselect.arc'),
                os.path.join(scenedata_dirpath, language, 'mapselect.arc'),
            )
            filesizes = sum(os.path.getsize(f) for f in filepaths)
            COURSEMAPSELECT_MAX_SIZE = 2 * 1024 * 1024
            coursemapselect_max_size = COURSEMAPSELECT_MAX_SIZE
            if args.extended_memory:
                # The emulated memory has been extended by 6 MiB. Allow the file to grow a larger.
                coursemapselect_max_size += 5 * 1024 * 1024
            if filesizes > coursemapselect_max_size:
                message = (
                    f'Size of the "{filepaths[0]}" and "{filepaths[1]}" files combined '
                    f'({filesizes} bytes) is greater than the maximum size that is '
                    f'considered safe ({coursemapselect_max_size} bytes).'
                )
                if args.skip_filesize_check:
                    log.warning(message)
                    continue
                msg = (
                    f'{message}. Re-run with --skip-filesize-check to '
                    'circumvent this safety measure.'
                )
                raise MKDDExtenderError(msg)

        raise_if_canceled()

        if args.remove_movie_trailer:
            shutil.rmtree(os.path.join(iso_tmp_dir, 'files', 'Movie'))

        raise_if_canceled()

        # Generate description file.
        if args.add_description_file:
            write_description_file(
                args,
                added_course_names,
                added_author_names,
                battle_stages_enabled,
                iso_tmp_dir,
            )

        raise_if_canceled()

        if args.post_patching_script:
            log.info(f'Executing "{args.post_patching_script}" post-patching script...')
            execute_script(
                args.post_patching_script,
                {
                    'all_locals': locals(),
                    'args': args,
                    'iso_tmp_dir': iso_tmp_dir,
                    'game_id': game_id,
                },
            )

        raise_if_canceled()

        # Cross-check which files have been added, and then import all files from disk. While it
        # could be more efficient to compare timestamps and import only the ones that have really
        # changed, the truth is that the ISO image is going to be written straight away, and every
        # file will have to be read regardless.
        log.info('Preparing ISO image...')
        final_file_list = build_file_list(iso_tmp_dir)
        # Also drop from the list those directories and files that no longer exist in the image.
        for path in initial_file_list:
            if path not in final_file_list:
                dir_entry = gcm_file.dirs_by_path_lowercase.get(path.lower())
                if dir_entry is not None:
                    gcm_file.delete_directory(dir_entry)
                    continue
                file_entry = gcm_file.files_by_path_lowercase.get(path.lower())
                if file_entry is not None:
                    gcm_file.delete_file(file_entry)
        for path in final_file_list:
            if path not in initial_file_list:
                if os.path.isfile(os.path.join(iso_tmp_dir, path)):
                    gcm_file.add_new_file(path)
                else:
                    gcm_file.add_new_directory(path)
        gcm_file.import_all_files_from_disk(iso_tmp_dir)
        log.info('ISO image prepared.')

        raise_if_canceled()

        # It is paramount that the file list is sorted in the same order that has been used to
        # compute file indexes of the AST files in the Stream folder. Stock ISO files are sorted in
        # the correct order, but modified ISO files may have AST files in a different order.
        log.info('Sorting file list in asciibetical order...')
        gcm_file.file_entries = sorted(gcm_file.file_entries, key=lambda e: e.file_path.lower())
        for file_entry in gcm_file.file_entries:
            if hasattr(file_entry, 'children'):
                file_entry.children = sorted(file_entry.children, key=lambda e: e.file_path.lower())
        gcm_file.files_by_path = {
            k: gcm_file.files_by_path[k]
            for k in sorted(gcm_file.files_by_path.keys(), key=str.lower)
        }
        gcm_file.files_by_path_lowercase = {
            k: gcm_file.files_by_path_lowercase[k]
            for k in sorted(gcm_file.files_by_path_lowercase.keys())
        }
        gcm_file.changed_files = {
            k: gcm_file.changed_files[k]
            for k in sorted(gcm_file.changed_files.keys(), key=str.lower)
        }
        gcm_file.dirs_by_path = {
            k: gcm_file.dirs_by_path[k] for k in sorted(gcm_file.dirs_by_path.keys(), key=str.lower)
        }
        gcm_file.dirs_by_path_lowercase = {
            k: gcm_file.dirs_by_path_lowercase[k]
            for k in sorted(gcm_file.dirs_by_path_lowercase.keys())
        }

        raise_if_canceled()

        # Write the extended ISO file to the final location.
        log.info(f'Writing extended ISO image to "{args.output}"...')
        try:
            files_written = 0
            for _filepath, files_done in gcm_file.export_disc_to_iso_with_changed_files(
                args.output,
            ):
                if files_done > 0:
                    files_written = files_done
                raise_if_canceled()
        except gcm.MaxFileSizeError as e:
            msg = (
                f'ISO file is larger than the absolute maximum file size ({EXTREME_MAX_ISO_SIZE} '
                'bytes). Possible solutions: remove some audio tracks, downsample audio tracks, or '
                'remove some custom courses.'
            )
            raise MKDDExtenderError(msg) from e
        iso_size = os.path.getsize(args.output)
        human_readable_iso_size = round(os.path.getsize(args.output) / 1024.0 / 1024.0)
        log.info(f'ISO image written ({files_written} files - {human_readable_iso_size} MiB).')

        raise_if_canceled()

        if iso_size > EXTREME_MAX_ISO_SIZE:
            msg = (
                f'ISO file ({iso_size} bytes) is larger than the absolute maximum file size '
                f'({EXTREME_MAX_ISO_SIZE} bytes). Possible solutions: remove some audio tracks, '
                'downsample audio tracks, or remove some custom courses.'
            )
            raise MKDDExtenderError(msg)

        if iso_size > MAX_ISO_SIZE:
            log.warning(
                f'ISO file ({iso_size} bytes) is larger than the size that GameCube or Wii '
                f'support ({MAX_ISO_SIZE} bytes). The game will work on Dolphin, but will '
                'likely not work on real hardware.',
            )

        elapsed_time = time.monotonic() - start_time
        log.info(f'Process completed in {elapsed_time:.2f} seconds.')


def main() -> None:
    clean_stale_temp_dirs()

    # When no arguments are provided, the application will be launched in GUI mode. On Windows, if
    # the application is frozen, the mode is determined by the executable name.
    if not windows or not frozen:
        gui_mode = len(sys.argv) == 1 or '--gui' in sys.argv
    else:
        gui_mode = '-cli' not in os.path.basename(sys.executable)

    if gui_mode:
        try:
            import gui  # pylint: disable=import-outside-toplevel  # noqa: PLC0415

            sys.exit(gui.run())
        except ImportError as e:
            log.warning(f'Unable to launch GUI ("{e!s}"). Switching to command-line mode...')

    args = create_args_parser().parse_args()

    try:
        extend_game(args)
    except MKDDExtenderError as e:
        log.error(str(e))
        sys.exit(1)
    except AssertionError as e:
        log.exception(str(e) or 'Assertion error.')
        sys.exit(1)
    except Exception as e:
        log.exception(str(e) or 'Unknown error.')
        sys.exit(1)


if __name__ == '__main__':
    main()
