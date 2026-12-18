import router from '@ohos.router';
import { Theme, ThemeTokens } from '../common/Theme';
import { Language, LanguageCatalog } from '../common/Language';
import { Messages } from '../common/Constants';
import { AppSettings } from '../services/AppSettings';
import { PlatformService } from '../platform/PlatformService';

@Component
export struct SettingsPage {
  @StorageLink('manggo_theme_dark') @Watch('onThemeChange') dark: boolean = false;
  @StorageLink('manggo_theme_mode') themeMode: string = 'system';
  @State tokens: ThemeTokens = Theme.light();
  @StorageLink('manggo_tts_enabled') ttsEnabled: boolean = false;
  @StorageLink('manggo_clipboard_translate') clipboardTranslate: boolean = true;
  @StorageLink('manggo_float_auto_translate') floatAutoTranslate: boolean = false;
  @StorageLink('manggo_float_active') floatActive: boolean = false;
  @StorageLink('manggo_default_dst_lang') defaultDstLang: string = 'en';

  aboutToAppear(): void {
    this.tokens = Theme.of(this.dark);
  }

  private onThemeChange(): void {
    this.tokens = Theme.of(this.dark);
  }

  private defaultLangName(): string {
    const lang: Language | null = LanguageCatalog.byCode(this.defaultDstLang);
    if (lang === null) {
      return this.defaultDstLang;
    }
    return lang.name;
  }

  private themeModeLabel(): string {
    if (this.themeMode === 'dark') {
      return '深色';
    }
    if (this.themeMode === 'light') {
      return '浅色';
    }
    return '跟随系统';
  }

  private capabilityHint(): string {
    const hint: string = PlatformService.getInstance().capability().hint;
    if (hint.length === 0) {
      return '当前设备能力全部可用';
    }
    return hint;
  }

  private storageHint(): string {
    if (AppSettings.getInstance().isPersistent()) {
      return '';
    }
    return Messages.STORAGE_UNAVAILABLE;
  }

  private async selectThemeMode(mode: string): Promise<void> {
    await AppSettings.getInstance().setThemeMode(mode);
  }

  private async setTts(isOn: boolean): Promise<void> {
    await AppSettings.getInstance().setTtsEnabled(isOn);
  }

  private async setClipboardPrompt(isOn: boolean): Promise<void> {
    await AppSettings.getInstance().setClipboardTranslateEnabled(isOn);
  }

  private async setFloatAuto(isOn: boolean): Promise<void> {
    await AppSettings.getInstance().setFloatAutoTranslate(isOn);
  }

  private async toggleFloatingWindow(): Promise<void> {
    if (this.floatActive) {
      await PlatformService.getInstance().stopFloatingWindow();
      PlatformService.getInstance().showToast('已关闭悬浮翻译小窗');
      return;
    }
    const ok: boolean = await PlatformService.getInstance().startFloatingWindow();
    if (!ok) {
      PlatformService.getInstance().showToast('无法开启悬浮窗，请检查系统悬浮窗权限');
    } else {
      PlatformService.getInstance().showToast('悬浮翻译小窗已开启');
    }
  }

  private onLink(kind: string): void {
    if (kind === 'default') {
      router.pushUrl({ url: 'pages/LanguageSelectPage', params: { target: 'default' } });
    } else if (kind === 'float') {
      void this.toggleFloatingWindow();
    } else if (kind === 'ime') {
      PlatformService.getInstance().showToast('设置 → 系统 → 输入法 → 开启「Manggo 翻译键盘」');
    } else if (kind === 'about') {
      PlatformService.getInstance().showToast('Manggo Pro · HarmonyOS NEXT');
    }
  }

  build() {
    Scroll() {
      Column() {
        Text('设置')
          .fontSize(24)
          .fontWeight(FontWeight.Bold)
          .fontColor(this.tokens.label)
          .width('100%')
          .padding({ left: 16, top: 16, bottom: 10 })
          .textAlign(TextAlign.Start)

        Column() {
          // 深色外观：跟随系统 / 浅色 / 深色 三选一
          Column({ space: 10 }) {
            Row() {
              Text('深色外观').fontSize(15.5).fontColor(this.tokens.label)
              Blank()
              Text(this.themeModeLabel()).fontSize(12.5).fontColor(this.tokens.label3)
            }
            .width('100%')

            Row({ space: 4 }) {
              this.themeChip('跟随系统', 'system')
              this.themeChip('浅色', 'light')
              this.themeChip('深色', 'dark')
            }
            .width('100%')
            .padding(3)
            .borderRadius(10)
            .backgroundColor(this.tokens.surface2)
          }
          .width('100%')
          .padding({ left: 16, right: 16, top: 14, bottom: 14 })

          Divider().color(this.tokens.sep)
          this.switchRow('语音播报', this.ttsEnabled ? '点击译文语音按钮即可朗读' : '已关闭', 'tts')
          Divider().color(this.tokens.sep)
          this.linkRow('默认翻译语言', this.defaultLangName() + '（立即生效 · 下次启动沿用）', 'default')
          Divider().color(this.tokens.sep)
          this.linkRow('Manggo 翻译键盘', '支持中英拼音输入、剪贴板翻译与三连空格原地替换', 'ime')
          Divider().color(this.tokens.sep)
          this.linkRow(
            '全局悬浮翻译小窗',
            this.floatActive ? '已开启 · 点击关闭悬浮小窗' : '拖拽悬浮显示完整多行译文与剪贴板翻译',
            'float'
          )
          Divider().color(this.tokens.sep)
          this.switchRow(
            '剪贴板复制询问翻译',
            this.clipboardTranslate ? '切回前台检测到外部复制时顶部询问翻译' : '已关闭',
            'clipboard'
          )
          Divider().color(this.tokens.sep)
          this.switchRow(
            '悬浮小窗自动翻译',
            this.floatAutoTranslate ? '悬浮窗检测到新复制时自动翻译' : '默认询问模式，点按钮确认翻译',
            'floatAuto'
          )
          Divider().color(this.tokens.sep)
          this.linkRow('关于 Manggo Pro', '', 'about')
        }
        .width('92%')
        .backgroundColor(this.tokens.surface)
        .borderRadius(this.tokens.radiusMd)
        .border({ width: 1, color: this.tokens.sep })

        Text(this.capabilityHint())
          .fontSize(12)
          .fontColor(this.tokens.label3)
          .width('92%')
          .padding({ top: 12 })
          .textAlign(TextAlign.Start)

        if (this.storageHint().length > 0) {
          Text(this.storageHint())
            .fontSize(12)
            .fontColor(this.tokens.danger)
            .width('92%')
            .padding({ top: 6 })
            .textAlign(TextAlign.Start)
        }
      }
      .width('100%')
      .padding({ bottom: 24 })
    }
    .width('100%')
    .height('100%')
    .backgroundColor(this.tokens.bg)
    .scrollBar(BarState.Off)
  }

  @Builder
  themeChip(label: string, mode: string) {
    Text(label)
      .fontSize(13)
      .fontWeight(this.themeMode === mode ? FontWeight.Medium : FontWeight.Normal)
      .fontColor(this.themeMode === mode ? this.tokens.primary : this.tokens.label2)
      .textAlign(TextAlign.Center)
      .padding({ top: 7, bottom: 7 })
      .borderRadius(8)
      .backgroundColor(this.themeMode === mode ? this.tokens.surface : Color.Transparent)
      .layoutWeight(1)
      .onClick(() => {
        void this.selectThemeMode(mode);
      })
  }

  @Builder
  switchRow(title: string, subtitle: string, kind: string) {
    Row() {
      Column() {
        Text(title).fontSize(15.5).fontColor(this.tokens.label)
        if (subtitle.length > 0) {
          Text(subtitle).fontSize(12).fontColor(this.tokens.label3).margin({ top: 3 })
        }
      }
      .alignItems(HorizontalAlign.Start)
      .layoutWeight(1)

      if (kind === 'tts') {
        Toggle({ type: ToggleType.Switch, isOn: this.ttsEnabled })
          .selectedColor(this.tokens.primary)
          .onChange((isOn: boolean) => { void this.setTts(isOn); })
      } else if (kind === 'clipboard') {
        Toggle({ type: ToggleType.Switch, isOn: this.clipboardTranslate })
          .selectedColor(this.tokens.primary)
          .onChange((isOn: boolean) => { void this.setClipboardPrompt(isOn); })
      } else {
        Toggle({ type: ToggleType.Switch, isOn: this.floatAutoTranslate })
          .selectedColor(this.tokens.primary)
          .onChange((isOn: boolean) => { void this.setFloatAuto(isOn); })
      }
    }
    .width('100%')
    .padding({ left: 16, right: 16, top: 14, bottom: 14 })
  }

  @Builder
  linkRow(title: string, subtitle: string, kind: string) {
    Row() {
      Column() {
        Text(title).fontSize(15.5).fontColor(this.tokens.label)
        if (subtitle.length > 0) {
          Text(subtitle).fontSize(12).fontColor(this.tokens.label3).margin({ top: 3 })
        }
      }
      .alignItems(HorizontalAlign.Start)
      .layoutWeight(1)

      Text('›').fontSize(18).fontColor(this.tokens.label3)
    }
    .width('100%')
    .padding({ left: 16, right: 16, top: 14, bottom: 14 })
    .onClick(() => { this.onLink(kind); })
  }
}
