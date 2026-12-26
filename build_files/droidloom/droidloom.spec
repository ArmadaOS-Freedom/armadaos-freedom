%global debug_package %{nil}
%global __os_install_post %{nil}
%global _build_id_links none
%global _binary_payload w3.zstdio

Name:           droidloom-%{component}
Version:        0.1.0
Release:        %{upstream_release}.armada%{?dist}
Summary:        DroidLoom %{component} for the Armada Denial preview
License:        %{package_license}
URL:            https://github.com/denialwm/droidloom
ExclusiveArch:  aarch64
Source0:        %{name}-%{version}-%{upstream_release}-aarch64.pkg.tar.zst
Source1:        denial-session.conf
Source2:        denial-mobile.conf
Source3:        armada-denial-android.desktop
Source4:        denial-socket.conf

# Do not generate dependencies on Android's guest libraries.
AutoReqProv:    no
%if "%{component}" == "runtime"
Requires:       droidloom-image = 0.1.0-73.armada%{?dist}
Requires:       glibc >= 2.39, libgcc_s.so.1()(64bit), libgbm.so.1()(64bit), libdrm.so.2()(64bit)
Requires:       libwayland-client.so.0()(64bit), libwayland-server.so.0()(64bit), libxkbcommon.so.0()(64bit)
Requires:       libpipewire-0.3.so.0()(64bit), libvulkan.so.1()(64bit), pipewire, wireplumber
Requires:       systemd, /usr/bin/pkexec, util-linux, e2fsprogs, iproute, nftables
Requires:       (iptables-nft or iptables), android-tools, kmod, tar, zstd
%endif
%if "%{component}" == "image"
Requires:       droidloom-base = 0.1.0-49.armada%{?dist}
%endif

%description
DroidLoom runs Android apps as native Wayland windows. This package is an
input for the opt-in Armada Denial Mobile image on Lenovo Wuji DVT2.

%install
install -d "%{buildroot}"
tar -xf '%{SOURCE0}' -C "%{buildroot}" --no-same-owner \
    --exclude=.BUILDINFO --exclude=.MTREE --exclude=.PKGINFO --exclude=usr/share/libalpm
%if "%{component}" == "runtime"
for unit in droidloom.service droidloom-.service; do
    install -Dpm 0644 '%{SOURCE1}' "%{buildroot}%{_userunitdir}/$unit.d/50-armada-denial.conf"
done
install -Dpm 0644 '%{SOURCE4}' "%{buildroot}%{_userunitdir}/droidloom-.socket.d/50-armada-denial.conf"
install -Dpm 0644 '%{SOURCE2}' "%{buildroot}%{_userunitdir}/droidloom.service.d/60-armada-mobile.conf"
install -Dpm 0644 '%{SOURCE3}' "%{buildroot}%{_datadir}/applications/armada-denial-android.desktop"
sed -i '/^\[Install\]$/,$d' "%{buildroot}%{_unitdir}/droidloomd.service"
sed -i '/^\[Desktop Entry\]$/a OnlyShowIn=Denial;' "%{buildroot}%{_datadir}/applications/droidloom-install-apk.desktop"
%{_bindir}/python3 - "%{buildroot}%{_datadir}/droidloom/cell-template.json" <<'PY'
import json
from pathlib import Path
import sys

path = Path(sys.argv[1])
recipe = json.loads(path.read_text())
recipe['share_user_folders'] = False
recipe['shared_storage_directories'] = []
path.write_text(json.dumps(recipe, indent=2) + '\n')
PY
%endif

cd "%{buildroot}"
find . -mindepth 1 \( ! -type d -o -path '*/droidloom*' \) -printf '%%y %%P\n' | LC_ALL=C sort \
    | sed -e 's|^d |%%dir /|' -e 's|^[^%%] *|/|' -e 's|^/etc/|%%config(noreplace) /etc/|' \
    >'%{_builddir}/files'

%files -f %{_builddir}/files
%defattr(-,root,root,-)
