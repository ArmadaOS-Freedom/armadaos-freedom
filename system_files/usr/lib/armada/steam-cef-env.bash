# Sourced by non-interactive Bash descendants of Steam. Only the native
# WebHelper launcher should bypass Gamescope's Vulkan presentation layer.
case "$0" in
    */steamrtarm64/steamwebhelper.sh|./steamwebhelper.sh|steamwebhelper.sh)
        export DISABLE_GAMESCOPE_WSI=1
        unset BASH_ENV
        ;;
esac
