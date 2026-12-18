import router from '@ohos.router';
import { Theme, ThemeTokens } from '../common/Theme';
import { Messages, StoreKeys } from '../common/Constants';
import { Language, LanguageCatalog } from '../common/Language';
import { TranslationResult } from '../common/Result';
import { HistoryItem, VocabItem } from '../common/Models';
import { TranslationService } from '../services/TranslationService';
import { AppSettings } from '../services/AppSettings';
import { HistoryStore } from '../services/HistoryStore';
import { VocabStore } from '../services/VocabStore';
import { PlatformService } from '../platform/PlatformService';

@Component
export struct TranslatePage {
  @StorageLink('manggo_theme_dark') @Watch('onThemeChange') dark: boolean = false;
  @State tokens: ThemeTokens = Theme.light();

  @StorageLink('manggo_src_lang') srcLang: string = 'zh';
  @StorageLink('manggo_dst_lang') dstLang: string = 'en';
  @StorageLink('manggo_input') inputText: string = '';
  @StorageLink('manggo_output') outputText: string = '';
  @StorageLink('manggo_status') status: string = 'idle';
  @StorageLink('manggo_error') errorText: string = '';
  @StorageLink('manggo_clipboard_prompt_visible') clipboardPromptVisible: boolean = false;
  @StorageLink('manggo_float_active') floatActive: boolean = false;

  @State offlineHint: string = '';
  private requestToken: number = 0;

  aboutToAppear(): void {
    this.tokens = Theme.of(this.dark);
  }

  private onThemeChange(): void {
    this.tokens = Theme.of(this.dark);
  }

  private langName(code: string): string {
    const lang: Language | null = LanguageCatalog.byCode(code);
    if (lang === null) {
      return code;
    }
    return lang.name;
  }

  private hasCJK(text: string): boolean {
    for (let i = 0; i < text.length; i++) {
      const code: number = text.charCodeAt(i);
      if ((code >= 0x4E00 && code <= 0x9FFF) || (code >= 0x3400 && code <= 0x4DBF)) {
        return true;
      }
    }
    return false;
  }

  private hasLatin(text: string): boolean {
    for (let i = 0; i < text.length; i++) {
      const code: number = text.charCodeAt(i);
      if ((code >= 0x41 && code <= 0x5A) || (code >= 0x61 && code <= 0x7A)) {
        return true;
      }
    }
    return false;
  }

  /** 智能切向：配置为 中→英 但输入纯英文（或反之）时自动交换方向再翻译。 */
  private async autoSwitchDirectionIfNeeded(text: string): Promise<void> {
    const containsZh: boolean = this.hasCJK(text);
    const containsEn: boolean = this.hasLatin(text);
    if (this.srcLang === 'zh' && this.dstLang === 'en' && !containsZh && containsEn) {
      await this.swapLang();
    } else if (this.srcLang === 'en' && this.dstLang === 'zh' && containsZh) {
      await this.swapLang();
    }
  }

  private async swapLang(): Promise<void> {
    const oldSrc: string = this.srcLang;
    const oldDst: string = this.dstLang;
    this.srcLang = oldDst;
    this.dstLang = oldSrc;
    await AppSettings.getInstance().setLangPair(oldDst, oldSrc);
  }

  private async doTranslate(): Promise<void> {
    if (this.status === 'loading') {
      return;
    }
    const text: string = this.inputText.trim();
    if (text.length === 0) {
      this.errorText = Messages.EMPTY_INPUT;
      this.outputText = '';
      this.status = 'error';
      this.offlineHint = '';
      return;
    }
    PlatformService.getInstance().dismissKeyboard();
    await this.autoSwitchDirectionIfNeeded(text);

    this.requestToken = this.requestToken + 1;
    const token: number = this.requestToken;
    this.status = 'loading';
    this.outputText = '';
    this.errorText = '';
    this.offlineHint = '';
    try {
      const result: TranslationResult =
        await TranslationService.translate(this.inputText, this.srcLang, this.dstLang);
      if (token !== this.requestToken) {
        return;
      }
      if (!result.ok || result.text.length === 0) {
        this.outputText = '';
        this.errorText = result.error.length > 0 ? result.error : Messages.EMPTY_RESULT;
        this.status = 'error';
        return;
      }
      this.outputText = result.text;
      this.status = result.online ? 'success' : 'offline';
      this.offlineHint = result.online ? '' : Messages.OFFLINE_HIT;
      if (this.floatActive) {
        PlatformService.getInstance().updateFloatingContent(
          this.langName(this.srcLang) + ' → ' + this.langName(this.dstLang),
          text,
          result.text
        );
      }
      const saved: boolean = await HistoryStore.getInstance().add(
        HistoryItem.create(this.inputText, result.text, result.from, result.to, result.online));
      if (!HistoryStore.getInstance().isPersistent() || !saved) {
        PlatformService.getInstance().showToast(Messages.STORAGE_UNAVAILABLE);
      }
    } catch (err) {
      if (token !== this.requestToken) {
        return;
      }
      this.outputText = '';
      this.errorText = Messages.NETWORK_UNAVAILABLE;
      this.status = 'error';
    }
  }

  private dismissClipboardPrompt(): void {
    this.clipboardPromptVisible = false;
    AppStorage.setOrCreate(StoreKeys.CLIPBOARD_PROMPT_VISIBLE, false);
  }

  private async translateFromClipboard(): Promise<void> {
    this.dismissClipboardPrompt();
    const text: string = await PlatformService.getInstance().readClipboardText();
    if (text.length === 0) {
      PlatformService.getInstance().showToast('剪贴板里没有可翻译的文本');
      return;
    }
    this.inputText = text;
    await this.doTranslate();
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

  private onQuick(kind: string): void {
    if (kind === 'copy') {
      void this.doCopy();
    } else if (kind === 'speak') {
      void this.doSpeak();
    } else if (kind === 'fav') {
      void this.doFav();
    } else if (kind === 'share') {
      void this.doShare();
    }
  }

  private async doCopy(): Promise<void> {
    if (this.outputText.length === 0) {
      return;
    }
    const ok: boolean = await PlatformService.getInstance().copyToClipboard(this.outputText);
    if (ok) {
      PlatformService.getInstance().showToast('已复制译文');
    } else {
      PlatformService.getInstance().showToast(Messages.COPY_FAILED);
    }
  }

  private async doSpeak(): Promise<void> {
    if (this.outputText.length === 0) {
      return;
    }
    if (!AppSettings.getInstance().isTtsEnabled()) {
      PlatformService.getInstance().showToast('请先在设置中开启语音播报');
      return;
    }
    const ok: boolean = await PlatformService.getInstance().speak(this.outputText, this.dstLang);
    if (!ok) {
      PlatformService.getInstance().showToast(Messages.TTS_UNAVAILABLE);
    }
  }

  private async doFav(): Promise<void> {
    if (this.inputText.trim().length === 0 || this.outputText.length === 0) {
      return;
    }
    const ok: boolean = await VocabStore.getInstance().add(
      VocabItem.create(this.inputText.trim(), this.outputText, this.srcLang, this.dstLang));
    if (ok) {
      PlatformService.getInstance().showToast('已加入生词本');
    } else {
      PlatformService.getInstance().showToast(Messages.STORAGE_UNAVAILABLE);
    }
  }

  private async doShare(): Promise<void> {
    if (this.outputText.length === 0) {
      return;
    }
    const ok: boolean =
      await PlatformService.getInstance().shareText(this.outputText, 'Manggo Pro 译文');
    if (!ok) {
      PlatformService.getInstance().showToast(Messages.SHARE_FALLBACK);
    }
  }

  build() {
    Column() {
      Row({ space: 10 }) {
        Text('翻译')
          .fontSize(26)
          .fontWeight(FontWeight.Bold)
          .fontColor(this.tokens.label)
        Blank()
        Text(this.floatActive ? '关闭小窗' : '悬浮小窗')
          .fontSize(12.5)
          .fontWeight(FontWeight.Medium)
          .fontColor(this.floatActive ? Color.White : this.tokens.primary)
          .padding({ left: 10, right: 10, top: 6, bottom: 6 })
          .borderRadius(14)
          .backgroundColor(this.floatActive ? this.tokens.primary : this.tokens.primarySoft)
          .onClick(() => {
            void this.toggleFloatingWindow();
          })
      }
      .width('100%')
      .padding({ left: 16, right: 16, top: 12, bottom: 8 })

      if (this.clipboardPromptVisible) {
        Row({ space: 8 }) {
          Text('检测到剪贴板有新内容，是否翻译？')
            .fontSize(13)
            .fontColor(this.tokens.label)
            .layoutWeight(1)
          Text('忽略')
            .fontSize(12.5)
            .fontColor(this.tokens.label2)
            .padding({ left: 8, right: 8, top: 4, bottom: 4 })
            .onClick(() => {
              this.dismissClipboardPrompt();
            })
          Text('翻译')
            .fontSize(12.5)
            .fontWeight(FontWeight.Medium)
            .fontColor(Color.White)
            .padding({ left: 10, right: 10, top: 5, bottom: 5 })
            .borderRadius(8)
            .backgroundColor(this.tokens.primary)
            .onClick(() => {
              void this.translateFromClipboard();
            })
        }
        .width('92%')
        .padding({ left: 12, right: 10, top: 8, bottom: 8 })
        .margin({ bottom: 8 })
        .borderRadius(12)
        .backgroundColor(this.tokens.surface)
        .border({ width: 1, color: this.tokens.sep })
      }

      Row({ space: 8 }) {
        Row() {
          Text(this.langName(this.srcLang))
            .fontSize(15)
            .fontWeight(FontWeight.Medium)
            .fontColor(this.tokens.label)
          Blank()
          Text('▾').fontSize(13).fontColor(this.tokens.label3)
        }
        .layoutWeight(1)
        .padding({ left: 14, right: 14, top: 12, bottom: 12 })
        .backgroundColor(this.tokens.surface)
        .borderRadius(this.tokens.radiusMd)
        .border({ width: 1, color: this.tokens.sep })
        .onClick(() => {
          PlatformService.getInstance().dismissKeyboard();
          router.pushUrl({ url: 'pages/LanguageSelectPage', params: { target: 'src' } });
        })

        Button() {
          Text('⇅').fontSize(18).fontColor(this.tokens.primary)
        }
        .width(42)
        .height(42)
        .borderRadius(21)
        .backgroundColor(this.tokens.primarySoft)
        .onClick(() => {
          void this.swapLang();
        })

        Row() {
          Text(this.langName(this.dstLang))
            .fontSize(15)
            .fontWeight(FontWeight.Medium)
            .fontColor(this.tokens.label)
          Blank()
          Text('▾').fontSize(13).fontColor(this.tokens.label3)
        }
        .layoutWeight(1)
        .padding({ left: 14, right: 14, top: 12, bottom: 12 })
        .backgroundColor(this.tokens.surface)
        .borderRadius(this.tokens.radiusMd)
        .border({ width: 1, color: this.tokens.sep })
        .onClick(() => {
          PlatformService.getInstance().dismissKeyboard();
          router.pushUrl({ url: 'pages/LanguageSelectPage', params: { target: 'dst' } });
        })
      }
      .width('100%')
      .padding({ left: 16, right: 16 })

      Stack({ alignContent: Alignment.Center }) {
        Scroll() {
          Column({ space: 18 }) {
            this.card('源语言 · ' + this.langName(this.srcLang), this.inputText, true)
            this.card('译文 · ' + this.langName(this.dstLang), this.outputText, false)
            if (this.errorText.length > 0) {
              Text(this.errorText)
                .fontSize(13)
                .fontColor(this.tokens.danger)
                .width('100%')
            }
            if (this.offlineHint.length > 0) {
              Text(this.offlineHint)
                .fontSize(12)
                .fontColor(this.tokens.label2)
                .width('100%')
                .padding(10)
                .backgroundColor(this.tokens.surface2)
                .borderRadius(this.tokens.radiusSm)
            }
            if (this.status === 'loading') {
              Text('翻译中…')
                .fontSize(13)
                .fontColor(this.tokens.primary)
            }
          }
          .width('100%')
          .padding({ left: 16, right: 16, top: 16, bottom: 24 })
        }
        .width('100%')
        .height('100%')
        .scrollBar(BarState.Off)

        Button() {
          Text('文A').fontSize(16).fontWeight(FontWeight.Medium).fontColor(Color.White)
        }
        .width(56)
        .height(56)
        .borderRadius(28)
        .backgroundColor(this.status === 'loading' ? this.tokens.label3 : this.tokens.primary)
        .shadow({ radius: 12, color: '#33000000', offsetX: 0, offsetY: 6 })
        .onClick(() => {
          void this.doTranslate();
        })
      }
      .layoutWeight(1)

      Row({ space: 10 }) {
        Column() {
          Text('·').fontSize(18).fontColor(this.tokens.label2)
          Text('复制').fontSize(11).fontColor(this.tokens.label2).margin({ top: 2 })
        }
        .layoutWeight(1)
        .padding({ top: 12, bottom: 12 })
        .backgroundColor(this.tokens.surface)
        .borderRadius(this.tokens.radiusSm)
        .border({ width: 1, color: this.tokens.sep })
        .onClick(() => { this.onQuick('copy'); })

        Column() {
          Text('·').fontSize(18).fontColor(this.tokens.label2)
          Text('语音').fontSize(11).fontColor(this.tokens.label2).margin({ top: 2 })
        }
        .layoutWeight(1)
        .padding({ top: 12, bottom: 12 })
        .backgroundColor(this.tokens.surface)
        .borderRadius(this.tokens.radiusSm)
        .border({ width: 1, color: this.tokens.sep })
        .onClick(() => { this.onQuick('speak'); })

        Column() {
          Text('·').fontSize(18).fontColor(this.tokens.label2)
          Text('收藏').fontSize(11).fontColor(this.tokens.label2).margin({ top: 2 })
        }
        .layoutWeight(1)
        .padding({ top: 12, bottom: 12 })
        .backgroundColor(this.tokens.surface)
        .borderRadius(this.tokens.radiusSm)
        .border({ width: 1, color: this.tokens.sep })
        .onClick(() => { this.onQuick('fav'); })

        Column() {
          Text('·').fontSize(18).fontColor(this.tokens.label2)
          Text('分享').fontSize(11).fontColor(this.tokens.label2).margin({ top: 2 })
        }
        .layoutWeight(1)
        .padding({ top: 12, bottom: 12 })
        .backgroundColor(this.tokens.surface)
        .borderRadius(this.tokens.radiusSm)
        .border({ width: 1, color: this.tokens.sep })
        .onClick(() => { this.onQuick('share'); })
      }
      .width('100%')
      .padding({ left: 16, right: 16, bottom: 12 })
    }
    .width('100%')
    .height('100%')
    .backgroundColor(this.tokens.bg)
    .onClick(() => {
      PlatformService.getInstance().dismissKeyboard();
    })
  }

  @Builder
  card(header: string, body: string, isInput: boolean) {
    Column() {
      Text(header).fontSize(11.5).fontColor(this.tokens.label3)
      if (isInput) {
        TextArea({ text: this.inputText, placeholder: '输入要翻译的内容…' })
          .fontSize(15.5)
          .fontColor(this.tokens.label)
          .placeholderColor(this.tokens.label3)
          .backgroundColor(Color.Transparent)
          .padding(0)
          .margin({ top: 6 })
          .constraintSize({ minHeight: 56, maxHeight: 140 })
          .onChange((value: string) => {
            this.inputText = value;
          })
      } else {
        if (body.length > 0) {
          Text(body)
            .fontSize(15.5)
            .fontColor(this.tokens.label)
            .lineHeight(23)
            .margin({ top: 8 })
        } else {
          Text('译文将显示在这里')
            .fontSize(14.5)
            .fontColor(this.tokens.label3)
            .margin({ top: 8 })
        }
      }
    }
    .alignItems(HorizontalAlign.Start)
    .width('100%')
    .padding(15)
    .backgroundColor(this.tokens.surface)
    .borderRadius(this.tokens.radiusMd)
    .border({ width: 1, color: this.tokens.sep })
  }
}
