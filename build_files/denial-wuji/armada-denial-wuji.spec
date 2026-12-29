Name:           armada-denial-wuji
Version:        0.7.10
Release:        2
Summary:        Denial compositor for the Lenovo Y700 Wuji DVT2 preview
License:        GPL-3.0-or-later
URL:            https://github.com/denialwm/denial
Source0:        deniald
Source1:        LICENSE
Source2:        GPL-3.0-only.txt
ExclusiveArch:  aarch64
Requires:       denial = 0.7.10-1
Requires:       denial-flutter-engine = 1:0.7.10-1

%global _buildhost armada-denial-wuji
%global use_source_date_epoch_as_buildtime 1
%global clamp_mtime_to_source_date_epoch 1
%global source_date_epoch_from_changelog 0
%global _binary_payload w9.gzdio
# Preserve the executable verified on the DVT2, including its build ID.
%global debug_package %{nil}
%global __os_install_post %{nil}

%description
Compositor with DPU rotation for the built-in Wuji panel and touch-aware
idle handling and fresh input-method key timestamps. Uses the upstream Denial launcher, Flutter engine and UI.

%install
install -Dpm 0755 %{SOURCE0} %{buildroot}%{_libexecdir}/armada/deniald-wuji
install -Dpm 0644 %{SOURCE1} %{buildroot}%{_licensedir}/%{name}/LICENSE
install -Dpm 0644 %{SOURCE2} %{buildroot}%{_licensedir}/%{name}/GPL-3.0-only.txt

%files
%license %{_licensedir}/%{name}/LICENSE
%license %{_licensedir}/%{name}/GPL-3.0-only.txt
%{_libexecdir}/armada/deniald-wuji
