#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Andrew Gunnerson
# SPDX-License-Identifier: GPL-3.0-only

import argparse
import base64
import json
import pathlib
import subprocess
import time
import webbrowser
from typing import Any, ClassVar

import requests
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import load_der_public_key
from pydantic import BaseModel, ConfigDict

BASE_URL = 'https://lsa.lenovo.com/Interface'


class DeviceInfo(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra='forbid')

    model: str
    imei: str | None
    imei2: str | None
    serial: str | None
    os_version: str | None
    modem_version: str | None
    blur_version: str | None
    fingerprint: str | None
    carrier: str | None
    sim_config: str | None
    channel_id: str | None
    category: str | None


def get_device_info_json(path: pathlib.Path) -> DeviceInfo:
    with open(path, 'r') as f:
        return DeviceInfo.model_validate(json.load(f))


def get_device_info_adb(device_id: str | None) -> DeviceInfo:
    if device_id is not None:
        device_args = ['-s', device_id]
    else:
        device_args = []

    output = subprocess.check_output(
        ['adb', *device_args, 'shell', 'getprop'],
        universal_newlines=True,
    )

    props: dict[str, str] = {}
    depth = 0
    start = None
    key = None

    for pos, c in enumerate(output):
        if c == '[':
            if depth == 0:
                start = pos + 1

            depth += 1
        elif c == ']':
            depth -= 1

            if depth == 0:
                if start is None:
                    raise ValueError(f'Unopened closing bracket at {pos}: {output!r}')

                if key is None:
                    key = output[start:pos]
                elif key not in props:
                    props[key] = output[start:pos]
                    key = None
                else:
                    raise ValueError(f'Duplicate property: {key!r}')

                start = None

    # Software Fix includes ro.product.model, but it's inconsistent with its
    # fastboot mode since this is the marketing model name.
    model = props.get('ro.boot.hardware.sku') or props.get('ro.product.model')
    if model is None:
        raise ValueError('Failed to determine device model')

    category = None

    # Yes, Software Fix hardcodes these two.
    if model == 'Lenovo PB2-690Y' or model == 'Lenovo PB2-690M':
        category = 'tablet'
    else:
        for prop in (
            'ro.lenovo.device',
            'ro.build.characteristics',
            'ro.odm.lenovo.device',
        ):
            value = props.get(prop)
            if value in ('phone', 'tablet'):
                category = value
                break

    return DeviceInfo(
        model=model,
        # There is no sane way to query the IMEI via adb.
        imei=None,
        imei2=None,
        serial=props.get('ro.serialno'),
        os_version=props.get('ro.build.display.id'),
        modem_version=(
            # Qualcomm.
            props.get('ril.baseband.config.version')
            # Also Qualcomm, but missing in Software Fix.
            or props.get('vendor.ril.baseband.config.version')
            # Samsung.
            or props.get('gsm.version.baseband')
            # MediaTek.
            or props.get('ro.build.version.incremental')
        ),
        blur_version=props.get('ro.build.version.full'),
        fingerprint=props.get('ro.build.fingerprint'),
        carrier=props.get('ro.carrier'),
        # This is presumably never used. Android returns values like 'dsds', but
        # the fastboot code path sets the value to 'Single' or 'Dual'.
        sim_config=props.get('persist.radio.multisim.config'),
        # Fastboot-only.
        channel_id=None,
        category=category,
    )


def get_device_info_fastboot(device_id: str | None) -> DeviceInfo:
    if device_id is not None:
        device_args = ['-s', device_id]
    else:
        device_args = []

    # fastboot sends all output to stderr.
    output_vars = subprocess.check_output(
        ['fastboot', *device_args, 'getvar', 'all'],
        stderr=subprocess.STDOUT,
        universal_newlines=True,
    )
    output_dualsim = subprocess.check_output(
        ['fastboot', *device_args, 'oem', 'hw', 'dualsim'],
        stderr=subprocess.STDOUT,
        universal_newlines=True,
    )

    vars_lists: dict[str, list[str]] = {}

    for line in (output_vars + output_dualsim).splitlines():
        if not line.startswith('(bootloader) '):
            continue

        key, delim, value = line[13:].partition(': ')
        if not delim:
            raise ValueError(f'Invalid line: {line}')

        # Long values are reported as arrays in order.
        if key.endswith(']'):
            bracket = key.rindex('[')
            index = int(key[bracket + 1:-1])
            key = key[:bracket]

            values = vars_lists.setdefault(key, [])
            if index != len(values):
                raise ValueError(f'Array variable out of order: {key!r}: [{index}]')

            values.append(value)
        else:
            values = vars_lists.setdefault(key, [])
            if values:
                raise ValueError(f'Duplicate variable: {key!r}')

            values.append(value)

    vars = {k: ''.join(v) for k, v in vars_lists.items()}

    model = vars.get('sku') or vars.get('ro.boot.hardware.sku')
    if model is None:
        raise ValueError('Failed to determine device model')

    os_version = vars.get('softwareVersion')
    fingerprint = vars.get('ro.build.fingerprint')
    if os_version is None and fingerprint is not None:
        pieces = fingerprint.split('/')
        if len(pieces) >= 4:
            os_version = pieces[3]

    modem_version = vars.get('version-baseband')
    if modem_version is not None and ' ' in modem_version:
        modem_version = modem_version.split(' ')[1]

    return DeviceInfo(
        model=model,
        imei=vars.get('imei'),
        # Software Fix never queries this.
        imei2=vars.get('imei2'),
        serial=vars.get('serialno'),
        os_version=os_version,
        modem_version=modem_version,
        blur_version=vars.get('ro.build.version.full'),
        fingerprint=fingerprint,
        carrier=vars.get('ro.carrier'),
        # Software Fix does this. It's inconsistent with the value obtained from
        # adb.
        sim_config='Dual' if vars.get('dualsim') == 'true' else 'Single',
        # Fastboot-only.
        channel_id=vars.get('channelid'),
        # Software Fix hardcodes this.
        category='phone',
    )


class LsaClient:
    def __init__(self, token: str):
        self.auth: str = f'Bearer {token}'
        self.pubkey: rsa.RSAPublicKey = self._get_fingerprint_pubkey()

    @staticmethod
    def _parse_api_response(r: requests.Response) -> Any:
        data = r.json()
        if data.get('code') != '0000':
            raise ValueError(f'Unsuccessful API response: {data}')

        return data

    def _request(
        self,
        endpoint: str,
        params: Any,
        with_auth: bool = True,
    ) -> Any:
        kwargs = {}

        if params is not None:
            kwargs['json'] = {
                'client': {
                    'version': '7.7.3.12',
                },
                'dparams': params,
                'language': 'en-US',
                'windowsInfo': 'Microsoft Windows 11 Enterprise, x64-based PC',
            }

        if with_auth:
            kwargs['headers'] = {
                'Authorization': self.auth,
                'X-Device-Fingerprint': self._get_fingerprint(endpoint),
            }

        r = requests.post(f'{BASE_URL}{endpoint}', **kwargs)
        r.raise_for_status()

        return self._parse_api_response(r)

    def _get_fingerprint_pubkey(self) -> rsa.RSAPublicKey:
        data = self._request('/common/rsa.jhtml', None, with_auth=False)
        pubkey_der = base64.b64decode(data['desc'])

        pubkey = load_der_public_key(pubkey_der)
        if not isinstance(pubkey, rsa.RSAPublicKey):
            raise TypeError(f'Expected RSA public key, but have: {pubkey}')

        return pubkey

    def _get_fingerprint(self, endpoint: str) -> str:
        unix_ms = time.time_ns() // 1_000_000

        last_segment = endpoint.split('/')[-1]
        prefix, delim, _ = last_segment.rpartition('.')
        if delim:
            endpoint = f'{prefix}interface'
        else:
            endpoint = last_segment

        plaintext = f'{unix_ms}|{self.auth}|{endpoint}'
        ciphertext = self.pubkey.encrypt(
            plaintext.encode('UTF-8'),
            padding.PKCS1v15(),
        )

        return base64.b64encode(ciphertext).decode('ASCII')

    def login_url(self) -> str:
        data = self._request(
            '/dictionary/getApiInfo.jhtml',
            {'key': 'TIP_URL'},
            with_auth=False,
        )

        return data['content']

    def get_required_params(self, model: str) -> list[str]:
        data = self._request(
            '/rescueDevice/getRomMatchParams.jhtml',
            {'modelName': model},
        )

        return data['content']['params']

    def get_firmware_url(
        self,
        device: DeviceInfo,
        params: dict[str, str],
        include_identifiers: bool,
    ) -> str:
        body = {
            'modelName': device.model,
            'params': {
                'category': device.category,
                **params,
            },
            # 1 if the source was not fastboot, but since we can get info from
            # any source, we'll just always pretend to have used fastboot.
            'matchType': 0,
        }

        optional_keys = {
            'channelId': device.channel_id,
        }

        if include_identifiers:
            optional_keys['imei'] = device.imei
            optional_keys['imei2'] = device.imei2
            optional_keys['sn'] = device.serial

        for key, value in optional_keys.items():
            if value is not None:
                body[key] = value

        data = self._request('/rescueDevice/getNewResource.jhtml', body)

        return data['content'][0]['romResource']['uri']


def parse_args():
    parser = argparse.ArgumentParser()

    subparsers = parser.add_subparsers(required=True, dest='subcommand')

    device_info = subparsers.add_parser(
        'device-info',
        help='Generate device info JSON',
    )

    login_url = subparsers.add_parser(
        'login-url',
        help='Get the login URL for browser authentication',
    )

    firmware_url = subparsers.add_parser(
        'firmware-url',
        help='Get firmware download URL for device',
    )
    firmware_url.add_argument(
        '-t', '--token',
        required=True,
        help='LSA API token',
    )
    firmware_url.add_argument(
        '--include-identifiers',
        action='store_true',
        help='Send IMEI and serial number in request',
    )

    for subcommand in [login_url, firmware_url]:
        subcommand.add_argument(
            '-b', '--browser',
            action='store_true',
            help='Automatically open URL in browser',
        )

    for subcommand in [device_info, firmware_url]:
        subcommand.add_argument(
            '-s', '--serial',
            help='Select specific adb/fastboot device',
        )

        info_group = subcommand.add_mutually_exclusive_group(required=True)

        info_group.add_argument(
            '--adb',
            action='store_true',
            help='Fetch device info via adb',
        )
        info_group.add_argument(
            '--fastboot',
            action='store_true',
            help='Fetch device info via fastboot',
        )

        if subcommand is not device_info:
            info_group.add_argument(
                '-i', '--info',
                metavar='PATH',
                type=pathlib.Path,
                help='Read device info from JSON file',
            )

    return parser.parse_args()


def get_device_info_args(args: argparse.Namespace, allow_file: bool) -> DeviceInfo:
    if args.adb:
        return get_device_info_adb(args.serial)
    elif args.fastboot:
        return get_device_info_fastboot(args.serial)
    elif allow_file and args.info:
        return get_device_info_json(args.info)
    else:
        assert False


def subcommand_device_info(args: argparse.Namespace):
    device_info = get_device_info_args(args, False)

    print(device_info.model_dump_json(indent=4))


def subcommand_login_url(args: argparse.Namespace):
    client = LsaClient('')
    url = client.login_url()

    print(url)

    if args.browser:
        webbrowser.open(url)


def subcommand_firmware_url(args: argparse.Namespace):
    device_info = get_device_info_args(args, True)
    client = LsaClient(args.token)

    required_params = client.get_required_params(device_info.model)
    missing_params: set[str] = set()
    params: dict[str, str] = {}

    for param in required_params:
        match param:
            case 'modelName':
                value = device_info.model
            case 'softwareVersion':
                value = device_info.os_version
            case 'fsgVersion.qcom' | 'fsgVersion.mtk' | 'fsgVersion.samsung':
                value = device_info.modem_version
            case 'blurVersion':
                value = device_info.blur_version
            case 'fingerPrint':
                value = device_info.fingerprint
            case 'roCarrier':
                value = device_info.carrier
            case 'simCount':
                value = device_info.sim_config
            # Software Fix also recognizes hwCode, but doesn't implement any way
            # to query a value for it.
            case _:
                raise ValueError(f'Server requires unsupported parameter: {param!r}')

        if value is None:
            missing_params.add(param)
        else:
            params[param] = value

    if missing_params:
        raise ValueError(f'Server requires parameters that are missing: {missing_params}')

    url = client.get_firmware_url(device_info, params, args.include_identifiers)

    print(url)

    if args.browser:
        webbrowser.open(url)


def main():
    args = parse_args()

    match args.subcommand:
        case 'device-info':
            subcommand_device_info(args)
        case 'login-url':
            subcommand_login_url(args)
        case 'firmware-url':
            subcommand_firmware_url(args)
        case arg:
            raise NotImplementedError(f'Invalid subcommand: {arg}')


if __name__ == '__main__':
    main()
