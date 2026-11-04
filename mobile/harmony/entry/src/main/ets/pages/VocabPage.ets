import { Theme, ThemeTokens } from '../common/Theme';
import { Messages } from '../common/Constants';
import { VocabItem } from '../common/Models';
import { VocabStore } from '../services/VocabStore';
import { PlatformService } from '../platform/PlatformService';

@Component
export struct VocabPage {
  @StorageLink('manggo_vocab_rev') @Watch('onRevChange') rev: number = 0;
  @StorageLink('manggo_theme_dark') @Watch('onThemeChange') dark: boolean = false;
  @State tokens: ThemeTokens = Theme.light();
  @State items: VocabItem[] = [];
  @State hint: string = '';

  aboutToAppear(): void {
    this.tokens = Theme.of(this.dark);
    this.reload();
  }

  private onThemeChange(): void {
    this.tokens = Theme.of(this.dark);
  }

  private onRevChange(): void {
    this.reload();
  }

  private reload(): void {
    this.items = VocabStore.getInstance().getAll();
    this.hint = VocabStore.getInstance().isPersistent() ? '' : Messages.STORAGE_UNAVAILABLE;
  }

  private async copyWord(word: string): Promise<void> {
    await PlatformService.getInstance().copyToClipboard(word);
  }

  private async remove(id: string): Promise<void> {
    await VocabStore.getInstance().remove(id);
    this.reload();
  }

  build() {
    Column() {
      Column() {
        Text('生词本')
          .fontSize(24)
          .fontWeight(FontWeight.Bold)
          .fontColor(this.tokens.label)
        Text('点击复制单词 · 点 ✕ 移除词条')
          .fontSize(12)
          .fontColor(this.tokens.label3)
          .margin({ top: 4 })
      }
      .alignItems(HorizontalAlign.Start)
      .width('100%')
      .padding({ left: 16, right: 16, top: 16, bottom: 10 })

      if (this.hint.length > 0) {
        Text(this.hint)
          .fontSize(12)
          .fontColor(this.tokens.danger)
          .width('100%')
          .padding({ left: 16, right: 16, bottom: 8 })
      }

      if (this.items.length === 0) {
        Column() {
          Text(Messages.VOCAB_EMPTY)
            .fontSize(14)
            .fontColor(this.tokens.label3)
        }
        .width('100%')
        .layoutWeight(1)
        .justifyContent(FlexAlign.Center)
      } else {
        List({ space: 12 }) {
          ForEach(this.items, (w: VocabItem) => {
            ListItem() {
              Row() {
                Column() {
                  Text(w.word)
                    .fontSize(15.5)
                    .fontWeight(FontWeight.Medium)
                    .fontColor(this.tokens.label)
                  Text(w.meaning)
                    .fontSize(13)
                    .fontColor(this.tokens.label3)
                    .margin({ top: 4 })
                  Text(w.srcLang + ' → ' + w.dstLang)
                    .fontSize(11)
                    .fontColor(this.tokens.label3)
                    .margin({ top: 6 })
                }
                .alignItems(HorizontalAlign.Start)
                .layoutWeight(1)
                .onClick(() => {
                  this.copyWord(w.word);
                })

                Text('✕')
                  .fontSize(16)
                  .fontColor(this.tokens.label3)
                  .padding({ left: 10, top: 4, bottom: 4 })
                  .onClick(() => {
                    this.remove(w.id);
                  })
              }
              .alignItems(VerticalAlign.Top)
              .width('100%')
              .padding(15)
              .backgroundColor(this.tokens.surface)
              .borderRadius(this.tokens.radiusMd)
              .border({ width: 1, color: this.tokens.sep })
            }
          }, (w: VocabItem) => w.id)
        }
        .layoutWeight(1)
        .width('92%')
        .padding({ top: 4, bottom: 12 })
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor(this.tokens.bg)
  }
}
