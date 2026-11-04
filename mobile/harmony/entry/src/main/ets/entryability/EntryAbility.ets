import AbilityConstant from '@ohos.app.ability.AbilityConstant';
import UIAbility from '@ohos.app.ability.UIAbility';
import Want from '@ohos.app.ability.Want';
import window from '@ohos.window';
import { StoreBootstrap } from '../services/StoreBootstrap';

/**
 * 应用主入口 Ability。
 *
 * onCreate 里先同步播种 AppStorage 默认值，保证页面首帧拿得到值；
 * 再异步加载本地持久化数据，加载失败保留默认值，不阻塞启动、不抛异常。
 */
export default class EntryAbility extends UIAbility {
  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    StoreBootstrap.seedDefaults();
    void StoreBootstrap.load(this.context).catch(() => {
      // 本地数据加载失败时保留 seedDefaults 播种的默认值，不影响页面启动
    });
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    windowStage.loadContent('pages/Index', (err) => {
      if (err.code) {
        return;
      }
    });
  }

  onWindowStageDestroy(): void {
  }

  onForeground(): void {
  }

  onBackground(): void {
  }

  onDestroy(): void {
  }
}
