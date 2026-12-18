import { InputMethodExtensionAbility, InputClient, inputMethodEngine, panel } from '@kit.IMEKit';
import { ConfigurationConstant, Want } from '@kit.AbilityKit';
import { ImeBridge } from './ImeBridge';
import { StoreKeys } from '../common/Constants';

/**
 * Manggo 翻译输入法（HarmonyOS NEXT）。
 *
 * 接住系统下发的 InputClient，同步系统深/浅色模式给键盘面板，
 * 并挂接 pages/KeyboardPanel（中英拼音 + 剪贴板翻译 + 三连空格翻译）。
 */
export default class ManggoImeAbility extends InputMethodExtensionAbility {
  private keyboardPanel: panel.Panel | undefined = undefined;
  private inputMethodAbility = inputMethodEngine.getInputMethodAbility();

  private syncColorMode(): void {
    const isDark: boolean =
      this.context.config?.colorMode === ConfigurationConstant.ColorMode.COLOR_MODE_DARK;
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, isDark);
  }

  onCreate(want: Want): void {
    this.syncColorMode();

    this.inputMethodAbility.on('inputStart', (client: InputClient) => {
      this.syncColorMode();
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

  onDestroy(): void {
    if (this.keyboardPanel !== undefined) {
      this.keyboardPanel.destroy();
      this.keyboardPanel = undefined;
    }
    ImeBridge.getInstance().detach();
  }
}
