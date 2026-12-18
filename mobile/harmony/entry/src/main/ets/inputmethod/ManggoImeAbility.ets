import { InputMethodExtensionAbility, InputClient, inputMethodEngine, panel } from '@kit.IMEKit';
import { Configuration, ConfigurationConstant, Want } from '@kit.AbilityKit';
import { ImeBridge } from './ImeBridge';
import { StoreKeys } from '../common/Constants';

/**
 * Manggo 翻译输入法（HarmonyOS NEXT）。
 *
 * 接住系统下发的 InputClient，实时同步系统深/浅色模式给键盘面板，
 * 并挂接 pages/KeyboardPanel（中英拼音 + 剪贴板翻译 + 三连空格翻译）。
 */
export default class ManggoImeAbility extends InputMethodExtensionAbility {
  private keyboardPanel: panel.Panel | undefined = undefined;
  private inputMethodAbility = inputMethodEngine.getInputMethodAbility();

  onCreate(want: Want): void {
    const isDark: boolean =
      this.context.config.colorMode === ConfigurationConstant.ColorMode.COLOR_MODE_DARK;
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, isDark);

    this.inputMethodAbility.on('inputStart', (client: InputClient) => {
      ImeBridge.getInstance().attach(client);
      ImeBridge.getInstance().status('空格 ×3 翻译这一段');
    });
    this.inputMethodAbility.on('inputStop', (client: InputClient) => {
      ImeBridge.getInstance().detach();
    });

    const panelInfo: panel.PanelInfo = {
      type: panel.PanelType.SOFT_KEYBOARD
    };
    this.keyboardPanel = panel.createPanel(this.context, panelInfo);
    this.keyboardPanel.setUiContent('pages/KeyboardPanel');
  }

  onConfigurationUpdate(newConfig: Configuration): void {
    const isDark: boolean =
      newConfig.colorMode === ConfigurationConstant.ColorMode.COLOR_MODE_DARK;
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, isDark);
  }

  onDestroy(): void {
    if (this.keyboardPanel !== undefined) {
      this.keyboardPanel.destroy();
      this.keyboardPanel = undefined;
    }
    ImeBridge.getInstance().detach();
  }
}
