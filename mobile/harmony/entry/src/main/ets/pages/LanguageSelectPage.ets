import router from '@ohos.router';
import { Theme, ThemeTokens } from '../common/Theme';
import { Language, LanguageCatalog } from '../common/Language';
import { AppSettings } from '../services/AppSettings';

@Entry
@Component
struct LanguageSelectPage {
  @StorageLink('manggo_theme_dark') @Watch('onThemeChange') dark: boolean = false;
  @State tokens: ThemeTokens = Theme.light();

  @StorageLink('manggo_src_lang') srcLang: string = 'zh';
  @StorageLink('manggo_dst_lang') dstLang: string = 'en';
  @StorageLink('manggo_default_dst_lang') defaultDstLang: string = 'en';

  @State keyword: string = '';
  @State results: Language[] = LanguageCatalog.all();
  private target: string = 'src';

  aboutToAppear(): void {
    this.tokens = Theme.of(this.dark);
    const params: Object = router.getParams();
    if (params !== undefined && params !== null) {
      const obj: Record<string, string> = params as Record<string, string>;
      const t: string = obj['target'];
      if (t !== undefined && t !== null && t.length > 0) {
        this.target = t;
      }
    }
  }

  private onThemeChange(): void {
    this.tokens = Theme.of(this.dark);
  }

  private selectedCode(): string {
    if (this.target === 'src') {
      return this.srcLang;
    }
    if (this.target === 'dst') {
      return this.dstLang;
    }
    return this.defaultDstLang;
  }

  private commonResults(): Language[] {
    const out: Language[] = [];
    for (let i = 0; i < this.results.length; i++) {
      const code: string = this.results[i].code;
      if (code === 'zh' || code === 'en' || code === 'ja' || code === 'ko') {
        out.push(this.results[i]);
      }
    }
    return out;
  }

  private otherResults(): Language[] {
    const out: Language[] = [];
    for (let i = 0; i < this.results.length; i++) {
      const code: string = this.results[i].code;
      if (code !== 'zh' && code !== 'en' && code !== 'ja' && code !== 'ko') {
        out.push(this.results[i]);
      }
    }
    return out;
  }

  private async pick(lang: Language): Promise<void> {
    if (this.target === 'src') {
      await AppSettings.getInstance().setLangPair(lang.code, this.dstLang);
    } else if (this.target === 'dst') {
      await AppSettings.getInstance().setLangPair(this.srcLang, lang.code);
    } else {
      await AppSettings.getInstance().setDefaultDstLang(lang.code);
    }
    router.back();
  }

  build() {
    Column() {
      Row() {
        Text('‹')
          .fontSize(26)
          .fontColor(this.tokens.label)
          .padding({ left: 6, right: 6 })
          .onClick(() => router.back())
        Text('选择语言')
          .fontSize(18)
          .fontWeight(FontWeight.Bold)
          .fontColor(this.tokens.label)
          .margin({ left: 8 })
        Blank()
      }
      .width('100%')
      .padding({ left: 12, right: 16, top: 12, bottom: 12 })

      TextInput({ text: this.keyword, placeholder: '搜索语言' })
        .fontSize(14)
        .fontColor(this.tokens.label)
        .width('92%')
        .padding(12)
        .backgroundColor(this.tokens.surface2)
        .borderRadius(13)
        .onChange((value: string) => {
          this.keyword = value;
          this.results = LanguageCatalog.filter(value);
        })

      List() {
        ListItem() {
          Text('常用')
            .fontSize(13)
            .fontColor(this.tokens.label3)
            .padding({ left: 16, top: 14, bottom: 6 })
        }

        ForEach(this.commonResults(), (lang: Language) => {
          ListItem() {
            this.row(lang)
          }
        })

        ListItem() {
          Text('其他')
            .fontSize(13)
            .fontColor(this.tokens.label3)
            .padding({ left: 16, top: 14, bottom: 6 })
        }

        ForEach(this.otherResults(), (lang: Language) => {
          ListItem() {
            this.row(lang)
          }
        })
      }
      .layoutWeight(1)
      .width('100%')
      .margin({ top: 12 })
    }
    .width('100%')
    .height('100%')
    .backgroundColor(this.tokens.bg)
  }

  @Builder
  row(lang: Language) {
    Row() {
      Text(lang.badge)
        .fontSize(10)
        .fontColor(this.tokens.label2)
        .width(28)
        .height(19)
        .textAlign(TextAlign.Center)
        .backgroundColor(this.tokens.surface2)
        .borderRadius(3)
      Text(lang.name)
        .fontSize(15.5)
        .fontColor(this.tokens.label)
        .margin({ left: 12 })
      Blank()
      if (lang.code === this.selectedCode()) {
        Text('✓').fontSize(16).fontColor(this.tokens.primary)
      }
    }
    .width('100%')
    .padding({ left: 16, right: 16, top: 14, bottom: 14 })
    .onClick(() => { this.pick(lang); })
  }
}
