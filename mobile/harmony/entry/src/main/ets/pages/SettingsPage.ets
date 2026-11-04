import router from '@ohos.router';
import { Theme, ThemeTokens } from '../common/Theme';
import { Language, LanguageCatalog } from '../common/Language';
import { Messages } from '../common/Constants';
import { AppSettings } from '../services/AppSettings';
import { PlatformService } from '../platform/PlatformService';

@Component
export struct SettingsPage {
  @StorageLink('manggo_theme_dark') @Watch('onThemeChange') dark: boolean = false;
  @State tokens: ThemeTokens = Theme.light();
  @StorageLink('manggo_tts_enabled') @Watch('onThemeChange') ttsEnabled: boolean = false;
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

  private async setDarkMode(isOn: boolean): Promise<void> {
    await AppSettings.getInstance().setDark(isOn);
  }

  private async setTts(isOn: boolean): Promise<void> {
    await AppSettings.getInstance().setTtsEnabled(isOn);
  }

  private onLink(kind: string): void {
    if (kind === 'default') {
      router.pushUrl({ url: 'pages/LanguageSelectPage', params: { target: 'default' } });
    } else if (kind === 'about') {
      PlatformService.getInstance().showToast('Manggo Pro · HarmonyOS NEXT');
    }
  }

  build() {
    Column() {
      Text('设置')
        .fontSize(24)
        .fontWeight(FontWeight.Bold)
        .fontColor(this.tokens.label)
        .width('100%')
        .padding({ left: 16, top: 16, bottom: 10 })
        .textAlign(TextAlign.Start)

      Column() {
        this.switchRow('深色外观', '跟随系统或手动开启', true)
        Divider().color(this.tokens.sep)
        this.switchRow('语音播报', '', false)
        Divider().color(this.tokens.sep)
        this.linkRow('默认翻译语言', this.defaultLangName() + '（立即生效 · 下次启动沿用）', 'default')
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

      Blank()
    }
    .width('100%')
    .height('100%')
    .backgroundColor(this.tokens.bg)
  }

  @Builder
  switchRow(title: string, subtitle: string, isDark: boolean) {
    Row() {
      Column() {
        Text(title).fontSize(15.5).fontColor(this.tokens.label)
        if (subtitle.length > 0) {
          Text(subtitle).fontSize(12).fontColor(this.tokens.label3).margin({ top: 3 })
        }
      }
      .alignItems(HorizontalAlign.Start)
      .layoutWeight(1)

      if (isDark) {
        Toggle({ type: ToggleType.Switch, isOn: this.dark })
          .selectedColor(this.tokens.primary)
          .onChange((isOn: boolean) => { this.setDarkMode(isOn); })
      } else {
        Toggle({ type: ToggleType.Switch, isOn: this.ttsEnabled })
          .selectedColor(this.tokens.primary)
          .onChange((isOn: boolean) => { this.setTts(isOn); })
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
