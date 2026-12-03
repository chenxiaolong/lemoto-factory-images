# lemoto-factory-images

lemoto-factory-images is a small unofficial script to fetch factory firmware image URLs for  Lenovo/Motorola Android devices.

It is useful for users running OS's, like Linux, where the official Software Fix application is not supported.

**Note**: This does not and cannot bypass any restrictions on the server. Similar to the official Software Fix application, logging in with a Lenovo account is required to access the firmware images.

### Usage

First, install `uv` or manually set up a Python virtualenv.

#### Logging in

Logging in via a browser is required. The server requires authentication for querying firmware information, which uses an API token obtained via OAuth login with a Lenovo account.

To obtain the API token:

1. Install [`userscript.js`](./userscript.js) using the [Violentmonkey](https://violentmonkey.github.io/) browser extension or any other userscript extension.

    This is a very simple userscript that changes the login success page to show the API token on screen instead of attempting to launch the official Software Fix application. It has no access to any other page (see `@match` at the top of the script).

2. Open the login URL in a browser to log in with a Lenovo account.

    ```bash
    uv run lemoto-factory-images.py login-url --browser
    ```

    Omit `--browser` to just print out the URL without opening it.

3. A few seconds after successfully logging in, the userscript will show a blank white page that says `API token: <value>` in the middle. Save a copy of that API token.

    Note that this token is _not_ permanent and expires relatively quickly. Whenever it expires (`Invalid token` error), it's necessary to log in again to get a new API token.

#### Getting the firmware URL

The server does not allow fetching firmware with just a model number. It requires other information from the device as well. The device must either have adb enabled (developer options -> USB debugging) or be booted into the bootloader mode.

If adb is available, run:

```bash
uv run lemoto-factory-images.py firmware-url --adb -t <API token>
```

or if the device is bootloader mode, run:

```bash
uv run lemoto-factory-images.py firmware-url --fastboot -t <API token>
```

The command will print out the download URL for the firmware, which can be downloaded either in a browser or with a CLI tool like curl/wget/aria2. Passing in `--browser` will automatically open the link in the default browser.

**Note**: Unlike the official Software Fix application, this script does _not_ send the device's IMEI and serial number by default. However, for some device models, it might potentially be required. Passing in `--include-identifiers` will cause these identifiers to be sent.

#### Prefetching device info

It can be annoying to require the device to be connected for fetching the firmware URL. To avoid this, it is possible to first save the device info to a file:

```bash
uv run lemoto-factory-images.py device-info --adb > info.json
# or
uv run lemoto-factory-images.py device-info --fastboot > info.json
```

and then later use it with:

```bash
uv run lemoto-factory-images.py firmware-url --info info.json -t <API token>
```

## Contributing

([AI policy](https://github.com/chenxiaolong/chenxiaolong/blob/master/AI_POLICY.md))

Bug fix pull requests are welcome and much appreciated!

If you are interested in implementing a new feature and would like to see it included in lemoto-factory-images, please open an issue to discuss it first.

## License

lemoto-factory-images is licensed under GPL-3.0-only. Please see [`LICENSE`](./LICENSE) for the full license text.
