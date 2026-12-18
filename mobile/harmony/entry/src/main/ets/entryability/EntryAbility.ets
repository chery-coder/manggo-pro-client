import AbilityConstant from '@ohos.app.ability.AbilityConstant';
import ConfigurationConstant from '@ohos.app.ability.ConfigurationConstant';
import { Configuration } from '@ohos.app.ability.Configuration';
import UIAbility from '@ohos.app.ability.UIAbility';
import Want from '@ohos.app.ability.Want';
import window from '@ohos.window';
import { StoreBootstrap } from '../services/StoreBootstrap';
import { AppSettings } from '../services/AppSettings';
import { PlatformService } from '../platform/PlatformService';

/**
 * 应用主入口 Ability。
 *
 * 1. onCreate：同步播种 AppStorage 默认值、同步系统深浅色并异步恢复持久化配置；
 * 2. onConfigurationUpdate：系统切换深/浅色时实时通知 AppSettings；
 * 3. onForeground：回到前台时静默检测外部剪贴板变更，弹出顶部询问横幅。
 */
export default class EntryAbility extends UIAbility {
  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    StoreBootstrap.seedDefaults();
    const isDark: boolean =
      this.context.config.colorMode === ConfigurationConstant.ColorMode.COLOR_MODE_DARK;
    AppSettings.getInstance().setSystemDark(isDark);
    void StoreBootstrap.load(this.context).then(() => {
      PlatformService.getInstance().syncClipboardChangeCount();
    }).catch(() => {
      // 本地数据加载失败时保留 seedDefaults 播种的默认值，不影响页面启动
    });
  }

  onConfigurationUpdate(newConfig: Configuration): void {
    const isDark: boolean =
      newConfig.colorMode === ConfigurationConstant.ColorMode.COLOR_MODE_DARK;
    AppSettings.getInstance().setSystemDark(isDark);
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    PlatformService.getInstance().setWindowStage(windowStage);
    windowStage.loadContent('pages/Index', (err) => {
      if (err.code) {
        return;
      }
    });
  }

  onWindowStageDestroy(): void {
    void PlatformService.getInstance().stopFloatingWindow();
  }

  onForeground(): void {
    void PlatformService.getInstance().checkClipboardOnForeground(
      AppSettings.getInstance().isClipboardTranslateEnabled()
    );
  }

  onBackground(): void {
  }

  onDestroy(): void {
    void PlatformService.getInstance().stopFloatingWindow();
  }
}
