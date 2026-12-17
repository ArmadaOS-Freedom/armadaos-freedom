/* SPDX-License-Identifier: GPL-3.0-only */
#include "device_info.h"
#include "dt.h"
#include <string.h>

/* Root #address-cells / #size-cells. Only 1 or 2 are supported; the DT
 * defaults are 2/1. Returns -1 for a malformed or unsupported value. */
static int root_cells(const void *fdt, const char *property, int fallback)
{
    int len;
    uint32_t value;
    const fdt32_t *p = fdt_getprop(fdt, 0, property, &len);

    if (!p)
        return len == -FDT_ERR_NOTFOUND ? fallback : -1;
    if (len != 4)
        return -1;
    value = fdt32_to_cpu(*p);
    if (value < 1 || value > 2)
        return -1;
    return (int)value;
}

/* A root child is a memory node when it carries a valid device_type = "memory"
 * or, only when device_type is absent, when its node name is "memory" or a
 * "memory@..." variant. A present but non-memory device_type never falls back
 * to the node name. */
static bool is_memory_node(const void *fdt, int node)
{
    int len;
    const char *name;
    const void *device_type = fdt_getprop(fdt, node, "device_type", &len);

    if (device_type && len >= 0) {
        const char *s = dt_string(fdt, node, "device_type");
        return s && strcmp(s, "memory") == 0;
    }
    name = fdt_get_name(fdt, node, NULL);
    if (!name)
        return false;
    return strcmp(name, "memory") == 0 || strncmp(name, "memory@", 7) == 0;
}

static bool list_contains(const char *list, int len, const char *entry)
{
    return fdt_stringlist_contains(list, len, entry) > 0;
}

/* True when list is a well formed nonempty string list: at least one entry,
 * no empty entry and a terminal NUL. */
static bool compatible_list_valid(const char *list, int len)
{
    int off;

    if (!list || len <= 0 || list[len - 1] != '\0')
        return false;
    for (off = 0; off < len;) {
        size_t entry = strlen(list + off);
        if (!entry)
            return false;
        off += (int)entry + 1;
    }
    return off == len;
}

bool device_wuji_storage_matches(const void *fdt)
{
    uint64_t base, bytes;
    int len;
    const fdt32_t *spec;
    if (!fdt) return false;
    const int ufs = fdt_path_offset(fdt, "/soc/ufshc@1d84000");
    const int smmu = fdt_path_offset(fdt, "/soc/apps-smmu@15000000");
    if (ufs < 0 || smmu < 0 || !dt_available(fdt, ufs) || !dt_available(fdt, smmu) ||
        fdt_node_check_compatible(fdt, ufs, "qcom,ufshc") ||
        fdt_node_check_compatible(fdt, smmu, "qcom,qsmmu-v500") ||
        dt_raw_reg(fdt, ufs, 0, &base, &bytes) || base != 0x1d84000 || bytes != 0x3000 ||
        dt_raw_reg(fdt, smmu, 0, &base, &bytes) || base != 0x15000000 || bytes != 0x100000)
        return false;
    spec = fdt_getprop(fdt, smmu, "#iommu-cells", &len);
    if (!spec || len != 4 || fdt32_to_cpu(spec[0]) != 2) return false;
    spec = fdt_getprop(fdt, ufs, "iommus", &len);
    return spec && len == 12 &&
           fdt_node_offset_by_phandle(fdt, fdt32_to_cpu(spec[0])) == smmu &&
           fdt32_to_cpu(spec[1]) == 0x60 && fdt32_to_cpu(spec[2]) == 0;
}

/* Sum the reg sizes of every enabled root-level memory node. Any malformed
 * input, unsupported cell count, zero-sized tuple, address-end overflow, or
 * sum overflow makes the whole total unknown. Returns 0 with *total set on
 * success, -1 when unknown. */
static int memory_total(const void *fdt, uint64_t *total)
{
    int ac = root_cells(fdt, "#address-cells", 2);
    int sc = root_cells(fdt, "#size-cells", 1);
    int tuple, node;
    uint64_t sum = 0;
    bool any = false;

    if (ac < 0 || sc < 0)
        return -1;
    tuple = ac + sc;

    fdt_for_each_subnode(node, fdt, 0) {
        int reg_len, banks, i;
        const fdt32_t *reg;

        if (!is_memory_node(fdt, node) || !dt_available(fdt, node))
            continue;
        any = true;
        reg = fdt_getprop(fdt, node, "reg", &reg_len);
        if (!reg || reg_len <= 0 || reg_len % (tuple * 4))
            return -1;
        banks = reg_len / (tuple * 4);
        for (i = 0; i < banks; ++i) {
            uint64_t address, size;

            if (dt_raw_reg(fdt, node, (unsigned)i, &address, &size))
                return -1;
            if (!size)
                return -1;
            if (sum > UINT64_MAX - size)
                return -1;
            sum += size;
        }
    }
    if (!any)
        return -1;

    *total = sum;
    return 0;
}

/* The measured stock active-reference fingerprint shared by the two stock
 * board callers: the .096 TB322FC (Elden, CPHY) and the DTB12+DTBO47 TB323FU
 * (Baldur, DPHY). Only this exact shape has evidence; the .259 BL runtime FDT
 * is unverified and any other layout stays UNKNOWN. The caller supplies the
 * exact panel node name and qcom,mdss-dsi-panel-name it measured. The
 * fingerprint requires the exact /soc/qcom,dsi-display-primary node (single
 * "qcom,dsi-display" compatible, "primary" label, itself and its ancestors
 * available) to resolve its single-cell nonzero qcom,dsi-default-panel, via
 * dt_reference index 0, to one unique enabled node whose name and panel name
 * match. No alternative primary and no standby panel is ever searched. */
static int stock_primary_panel(const void *fdt)
{
    int primary;
    uint32_t phandle;
    const char *s;

    primary = fdt_path_offset(fdt, "/soc/qcom,dsi-display-primary");
    if (primary < 0 || !dt_available(fdt, primary))
        return -1;
    s = dt_string(fdt, primary, "compatible");
    if (!s || strcmp(s, "qcom,dsi-display") != 0)
        return -1;
    s = dt_string(fdt, primary, "label");
    if (!s || strcmp(s, "primary") != 0)
        return -1;

    if (dt_u32(fdt, primary, "qcom,dsi-default-panel", &phandle) || !phandle)
        return -1;
    return dt_reference(fdt, primary, "qcom,dsi-default-panel", 0);
}

static bool panel_is(const void *fdt, int panel, const char *node_name,
                     const char *panel_name)
{
    const char *name, *description;

    if (panel < 0)
        return false;
    name = fdt_get_name(fdt, panel, NULL);
    description = dt_string(fdt, panel, "qcom,mdss-dsi-panel-name");
    return name && description && !strcmp(name, node_name) &&
           !strcmp(description, panel_name);
}

static bool stock_active_panel(const void *fdt, const char *node_name,
                               const char *panel_name)
{
    return panel_is(fdt, stock_primary_panel(fdt), node_name, panel_name);
}

static enum device_wuji_panel stock_wuji_panel(const void *fdt)
{
    const int spi = fdt_path_offset(fdt, "/soc/qcom,qupv3_4_geni_se@1ac0000/spi@1a80000");
    const int mdp = fdt_path_offset(fdt, "/soc/qcom,mdss_mdp@9800000");
    const char *compat;
    int touch, panel;

    if (spi < 0 || mdp < 0)
        return DEVICE_WUJI_PANEL_UNKNOWN;
    touch = fdt_subnode_offset(fdt, spi, "touch@0");
    if (touch < 0 || !dt_available(fdt, touch))
        return DEVICE_WUJI_PANEL_UNKNOWN;
    compat = dt_string(fdt, spi, "compatible");
    if (!compat || strcmp(compat, "qcom,spi-geni"))
        return DEVICE_WUJI_PANEL_UNKNOWN;
    compat = dt_string(fdt, touch, "compatible");
    if (!compat || strcmp(compat, "gt9976n_thp"))
        return DEVICE_WUJI_PANEL_UNKNOWN;
    panel = stock_primary_panel(fdt);
    if (panel < 0 || fdt_parent_offset(fdt, panel) != mdp)
        return DEVICE_WUJI_PANEL_UNKNOWN;

    if (panel_is(fdt, panel, "qcom,mdss_dsi_wuji_default_nt36523_csot_3k_dsc_vid",
                 "nt36523 3k fhd plus 165Hz DPHY video panel"))
        return DEVICE_WUJI_PANEL_NT36523;
    if (panel_is(fdt, panel, "qcom,mdss_dsi_wuji_rm693a0_tianma_dsc_cmd",
                 "rm693a0 amoled cmd mode dsi tianma panel with DSC 10bit"))
        return DEVICE_WUJI_PANEL_RM693A0;
    if (panel_is(fdt, panel, "qcom,mdss_dsi_wuji_rm693a0_tianma_dvt2_cmd",
                 "rm693a0 amoled cmd mode dsi tianma panel with DSC 10bit dvt2"))
        return DEVICE_WUJI_PANEL_RM693A0_DVT2;
    return DEVICE_WUJI_PANEL_UNKNOWN;
}

void device_info_read(const void *validated_fdt, struct device_info *info)
{
    const char *model, *compatible;
    int compat_len, off, rc;
    size_t cap, used;
    bool truncated, tb322, tb323, tb710, tb324, soc8750, soc8850, soc8650;
    uint64_t ram = 0;

    if (!info)
        return;
    memset(info, 0, sizeof(*info));
    info->board = DEVICE_BOARD_UNKNOWN;
    info->soc = DEVICE_SOC_UNKNOWN;
    if (!validated_fdt)
        return;

    /* An empty model string is an unknown model: only a nonempty, well formed
     * single dt_string marks the model known. */
    model = dt_string(validated_fdt, 0, "model");
    if (model && model[0]) {
        size_t length = strlen(model);

        cap = sizeof(info->model) - 1;
        used = length < cap ? length : cap;
        memcpy(info->model, model, used);
        info->model[used] = '\0';
        info->model_known = true;
        info->model_truncated = length > cap;
    }

    compatible = fdt_getprop(validated_fdt, 0, "compatible", &compat_len);
    if (compatible && compatible_list_valid(compatible, compat_len)) {
        cap = sizeof(info->compatible);
        used = 0;
        truncated = false;
        for (off = 0; off < compat_len;) {
            size_t entry = strlen(compatible + off) + 1;

            if (used + entry > cap) {
                truncated = true;
                break;
            }
            memcpy(info->compatible + used, compatible + off, entry);
            used += entry;
            off += (int)entry;
        }
        info->compatible_length = used;
        info->compatible_known = true;
        info->compatible_truncated = truncated;

        soc8750 = list_contains(compatible, compat_len, "qcom,sun") ||
                  list_contains(compatible, compat_len, "qcom,sunp") ||
                  list_contains(compatible, compat_len, "qcom,sm8750");
        soc8850 = list_contains(compatible, compat_len, "qcom,canoe") ||
                  list_contains(compatible, compat_len, "qcom,canoep") ||
                  list_contains(compatible, compat_len, "qcom,kaanapali") ||
                  list_contains(compatible, compat_len, "qcom,sm8850");
        soc8650 = list_contains(compatible, compat_len, "qcom,pineapple") ||
                  list_contains(compatible, compat_len, "qcom,pineapplep") ||
                  list_contains(compatible, compat_len, "qcom,sm8650");

        /* The trusted Linux reference pairing (elden + sm8750) is unchanged.
         * A stock TB322FC is additionally accepted from the measured .096
         * panel fingerprint, but only for an exact qcom,sunp root and never
         * when an SM8850-family marker is also present; the fingerprint is
         * not consulted otherwise (sun/sm8750 shapes are not measured). */
        tb322 = (list_contains(compatible, compat_len, "lenovo,elden") &&
                 list_contains(compatible, compat_len, "qcom,sm8750")) ||
                (list_contains(compatible, compat_len, "qcom,sunp") && !soc8850 &&
                 stock_active_panel(
                     validated_fdt,
                     "qcom,mdss_dsi_elden_nt36523_csot_3k_dsc_vid",
                     "nt36523 3k fhd plus 165Hz CPHY video panel"));

        /* A stock TB323FU carries the exact qcom,canoep root without any
         * SM8750-family marker; its board identity comes only from the
         * measured Baldur panel fingerprint. Named Lenovo entries are
         * accepted as before. */
        tb323 = list_contains(compatible, compat_len, "lenovo,tb323fu") ||
                list_contains(compatible, compat_len, "lenovo,baldur") ||
                (list_contains(compatible, compat_len, "qcom,canoep") && !soc8750 &&
                 stock_active_panel(
                     validated_fdt,
                     "qcom,mdss_dsi_baldur_nt36523_csot_3k_dsc_vid",
                     "nt36523 3k fhd plus 165Hz DPHY video panel"));
        /* Lenovo's stock SM8650 overlays carry only generic Pineapple
         * compatibles; a stock TB710FU is identified only by its exact root
         * family and the measured NT36532 dual-DSI panel fingerprint. */
        tb710 = list_contains(compatible, compat_len, "lenovo,tb710fu") ||
                ((list_contains(compatible, compat_len, "qcom,pineapple") ||
                  list_contains(compatible, compat_len, "qcom,pineapplep")) &&
                 !soc8750 && !soc8850 &&
                 stock_active_panel(
                     validated_fdt,
                     "qcom,mdss_dsi_nt36532_wqhd_dual_dsi_dsc_vid",
                     "nt36532_wqhd_dual_dsi_dsc_vid"));
        tb324 = false;
        if (!soc8750 && !soc8650) {
            if (list_contains(compatible, compat_len, "qcom,canoe"))
                info->wuji_default_panel = stock_wuji_panel(validated_fdt);
            tb324 = info->wuji_default_panel != DEVICE_WUJI_PANEL_UNKNOWN ||
                    (list_contains(compatible, compat_len, "lenovo,wuji") &&
                     list_contains(compatible, compat_len, "qcom,kaanapali"));
        }

        if ((int)tb322 + (int)tb323 + (int)tb710 + (int)tb324 == 1)
            info->board = tb322 ? DEVICE_BOARD_TB322FC :
                          tb323 ? DEVICE_BOARD_TB323FU :
                          tb710 ? DEVICE_BOARD_TB710FU : DEVICE_BOARD_TB324ZC;

        if ((int)soc8750 + (int)soc8850 + (int)soc8650 == 1)
            info->soc = soc8750 ? DEVICE_SOC_SM8750 :
                        soc8850 ? DEVICE_SOC_SM8850 : DEVICE_SOC_SM8650;
    }

    rc = memory_total(validated_fdt, &ram);
    if (!rc) {
        info->ram_known = true;
        info->dt_reported_ram_bytes = ram;
    }
}
