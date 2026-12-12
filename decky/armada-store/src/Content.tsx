import { FileSelectionType, openFilePicker } from "@decky/api";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import * as backend from "./armada-apps/backend";
import { addIcon } from "./armada-apps/icons";
import { addToSteam } from "./armada-apps/lib/shortcuts";
import { SectionMenu, SectionScreen, UpdatesScreen } from "./armada-apps/sections";
import { styles } from "./armada-apps/styles";
import { t } from "./armada-apps/i18n";
import { UPDATES_VIEW, useAppManager } from "./armada-apps/useAppManager";

export function Content() {
  const manager = useAppManager("Armada Store");
  const { locale, fontClass, catalog, message, view, toast } = manager;

  // Steam's own "Add a Non-Steam Game" browse button does nothing on the ARM
  // client (ValveSoftware/steam-for-linux#9447).
  const addNonSteamGame = () => {
    const home = catalog?.home || "/var/home/armada";
    openFilePicker(FileSelectionType.FILE, home, true, true)
      .then((result) => {
        const path = result.realpath || result.path;
        if (!path) return;
        backend.prepareShortcut(path)
          .then((launch) => addToSteam(launch).then(() => toast(launch.name, t("notifications.addedToSteam"))))
          .catch((error) => toast(t("notifications.couldNotAdd"), String(error)));
      })
      .catch(() => {});
  };

  if (!catalog) {
    return (
      <div className={fontClass} lang={locale}>
        <style>{styles}</style>
        <PanelSection title="Armada Store">
          <PanelSectionRow>
            <div>{message ?? t("common.loading")}</div>
          </PanelSectionRow>
        </PanelSection>
      </div>
    );
  }

  if (view === UPDATES_VIEW) {
    return (
      <div className={fontClass} lang={locale}>
        <style>{styles}</style>
        <UpdatesScreen manager={manager} />
      </div>
    );
  }

  const section = catalog.categories.find((entry) => entry.id === view);
  if (section) {
    return (
      <div className={fontClass} lang={locale}>
        <style>{styles}</style>
        <SectionScreen manager={manager} category={section} />
      </div>
    );
  }

  return (
    <div className={fontClass} lang={locale}>
      <style>{styles}</style>
      <SectionMenu manager={manager} title="Armada Store">
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={addNonSteamGame}>
            <div className="armada-store-row">
              {addIcon}
              <div className="armada-store-row-text">
                <div className="armada-store-row-name">{t("actions.addNonSteamGame")}</div>
              </div>
            </div>
          </ButtonItem>
        </PanelSectionRow>
      </SectionMenu>
    </div>
  );
}
