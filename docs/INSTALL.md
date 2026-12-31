# Install and try
Requires a user-installed Python 3.10 or later. No third-party runtime package or API credential required. From the source directory:
    python -m reliability_kit gui --work-dir runs/gui
Or use the portable .pyz file supplied with the release:
    python llm-reliability-kit-0.1.1.pyz gui --work-dir runs/gui
Windows may use py -3; macOS/Linux may use python3. The portable .pyz and wheel do not bundle Python and are not OS-native installers. Verify the release SHA256SUMS before opening. To install the supplied wheel without fetching dependencies:
    python -m pip install --no-deps llm_reliability_kit-0.1.1-py3-none-any.whl
Then run llm-reliability-kit-gui --work-dir runs/gui. The GUI binds only localhost, no external listener. See README for CLI examples. Native target OS testing is still pending; don't bypass OS warnings.
