import { InputMethodExtensionAbility, inputMethodEngine } from '@kit.IMEKit';
import { ConfigurationConstant, Want } from '@kit.AbilityKit';
import { ImeBridge } from './ImeBridge';
import { StoreKeys } from '../common/Constants';

/**
 * Manggo 翻译输入法（HarmonyOS NEXT）。
 *
 * 接住系统下发的 TextInputClient，同步系统深/浅色模式给键盘面板，
 * 并挂接 pages/KeyboardPanel（中英拼音 + 剪贴板翻译 + 三连空格翻译）。
 */
export default class ManggoImeAbility extends InputMethodExtensionAbility {
  private keyboardPanel: inputMethodEngine.Panel | undefined = undefined;
  private inputMethodAbility: inputMethodEngine.InputMethodAbility =
    inputMethodEngine.getInputMethodAbility();

  private syncColorMode(): void {
    const isDark: boolean =
      this.context.config?.colorMode === ConfigurationConstant.ColorMode.COLOR_MODE_DARK;
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, isDark);
  }

  onCreate(want: Want): void {
    this.syncColorMode();

    this.inputMethodAbility.on(
      'inputStart',
      (kbController: inputMethodEngine.KeyboardController, textInputClient: inputMethodEngine.TextInputClient) => {
        this.syncColorMode();
        ImeBridge.getInstance().attach(textInputClient);
        ImeBridge.getInstance().status('空格 ×3 翻译这一段');
      }
    );
    this.inputMethodAbility.on('inputStop', () => {
      ImeBridge.getInstance().detach();
    });

    const panelInfo: inputMethodEngine.PanelInfo = {
      type: inputMethodEngine.PanelType.SOFT_KEYBOARD,
      flag: inputMethodEngine.PanelFlag.FLG_FIXED
    };
    void this.inputMethodAbility.createPanel(this.context, panelInfo).then((created: inputMethodEngine.Panel) => {
      this.keyboardPanel = created;
      void created.setUiContent('pages/KeyboardPanel');
    }).catch(() => {
    });
  }

  onDestroy(): void {
    if (this.keyboardPanel !== undefined) {
      void this.inputMethodAbility.destroyPanel(this.keyboardPanel).catch(() => {
      });
      this.keyboardPanel = undefined;
    }
    ImeBridge.getInstance().detach();
  }
}
