import { Theme, ThemeTokens } from '../common/Theme';
import { Messages } from '../common/Constants';
import { HistoryItem } from '../common/Models';
import { HistoryStore } from '../services/HistoryStore';

@Component
export struct HistoryPage {
  @StorageLink('manggo_history_rev') @Watch('onRevChange') rev: number = 0;
  @StorageLink('manggo_theme_dark') @Watch('onThemeChange') dark: boolean = false;
  @State tokens: ThemeTokens = Theme.light();
  @State items: HistoryItem[] = [];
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
    this.items = HistoryStore.getInstance().getAll();
    this.hint = HistoryStore.getInstance().isPersistent() ? '' : Messages.STORAGE_UNAVAILABLE;
  }

  private formatTime(createdAt: string): string {
    if (createdAt.length < 16) {
      return createdAt;
    }
    return createdAt.substring(0, 16).replace('T', ' ');
  }

  private async remove(id: string): Promise<void> {
    await HistoryStore.getInstance().remove(id);
    this.reload();
  }

  private async clearAll(): Promise<void> {
    await HistoryStore.getInstance().clear();
    this.reload();
  }

  build() {
    Column() {
      Row() {
        Column() {
          Text('历史记录')
            .fontSize(24)
            .fontWeight(FontWeight.Bold)
            .fontColor(this.tokens.label)
          Text('本地存储 · 失败不写入')
            .fontSize(12)
            .fontColor(this.tokens.label3)
            .margin({ top: 4 })
        }
        .alignItems(HorizontalAlign.Start)
        .layoutWeight(1)

        Text('清空')
          .fontSize(13)
          .fontColor(this.tokens.danger)
          .padding({ left: 10, top: 6, bottom: 6 })
          .onClick(() => {
            this.clearAll();
          })
      }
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
          Text(Messages.HISTORY_EMPTY)
            .fontSize(14)
            .fontColor(this.tokens.label3)
        }
        .width('100%')
        .layoutWeight(1)
        .justifyContent(FlexAlign.Center)
      } else {
        List({ space: 12 }) {
          ForEach(this.items, (it: HistoryItem) => {
            ListItem() {
              Row() {
                Column() {
                  Text(it.srcText)
                    .fontSize(15.5)
                    .fontWeight(FontWeight.Medium)
                    .fontColor(this.tokens.label)
                  Text(it.dstText)
                    .fontSize(14)
                    .fontColor(this.tokens.label3)
                    .margin({ top: 6 })
                  Row() {
                    Text(this.formatTime(it.createdAt))
                      .fontSize(11)
                      .fontColor(this.tokens.label3)
                    if (it.online === false) {
                      Text('离线')
                        .fontSize(10)
                        .fontColor(this.tokens.accent)
                        .backgroundColor(this.tokens.primarySoft)
                        .borderRadius(4)
                        .padding({ left: 6, right: 6, top: 1, bottom: 1 })
                        .margin({ left: 8 })
                    }
                  }
                  .margin({ top: 8 })
                }
                .alignItems(HorizontalAlign.Start)
                .layoutWeight(1)

                Text('✕')
                  .fontSize(16)
                  .fontColor(this.tokens.label3)
                  .padding({ left: 10, top: 4, bottom: 4 })
                  .onClick(() => {
                    this.remove(it.id);
                  })
              }
              .alignItems(VerticalAlign.Top)
              .width('100%')
              .padding(15)
              .backgroundColor(this.tokens.surface)
              .borderRadius(this.tokens.radiusMd)
              .border({ width: 1, color: this.tokens.sep })
            }
          }, (it: HistoryItem) => it.id)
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
