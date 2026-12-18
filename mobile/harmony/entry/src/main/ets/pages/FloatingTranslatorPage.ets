import { Theme, ThemeTokens } from '../common/Theme';
import { HistoryItem } from '../common/Models';
import { TranslationResult } from '../common/Result';
import { TranslationService } from '../services/TranslationService';
import { HistoryStore } from '../services/HistoryStore';
import { PlatformService } from '../platform/PlatformService';

/**
 * 鸿蒙悬浮翻译小窗页面（对标 iOS 画中画悬浮窗与 Android 悬浮窗）。
 *
 * - 支持顶部拖拽、收起为「译」迷你悬浮球、深/浅色跟随主题；
 * - 译文区使用可滚动多行 Scroll 容器，长段译文完整展示不截断；
 * - 点「▶ 翻译剪贴板」原地读取剪贴板并翻译，同时写入翻译历史。
 */
@Entry
@Component
struct FloatingTranslatorPage {
  @StorageLink('manggo_theme_dark') @Watch('onThemeChange') dark: boolean = false;
  @StorageLink('manggo_float_title') floatTitle: string = 'Manggo 悬浮翻译';
  @StorageLink('manggo_float_source') floatSource: string = '复制任意文本后，点下方「翻译剪贴板」';
  @StorageLink('manggo_float_body') floatBody: string = '已开启悬浮翻译小窗，支持拖拽与完整多行显示';

  @State tokens: ThemeTokens = Theme.light();
  @State collapsed: boolean = false;
  @State translating: boolean = false;
  @State lastTranslated: string = '';

  private lastDragX: number = 0;
  private lastDragY: number = 0;

  aboutToAppear(): void {
    this.tokens = Theme.of(this.dark);
  }

  private onThemeChange(): void {
    this.tokens = Theme.of(this.dark);
  }

  private async translateClipboard(): Promise<void> {
    if (this.translating) {
      return;
    }
    const text: string = await PlatformService.getInstance().readClipboardText();
    if (text.length === 0) {
      PlatformService.getInstance().updateFloatingContent(
        '剪贴板为空',
        '请先复制一段文字再试',
        '支持中英文自动识别与多行完整显示'
      );
      return;
    }
    const clipped: string = text.length > 1500 ? text.substring(0, 1500) : text;
    this.translating = true;
    PlatformService.getInstance().updateFloatingContent('翻译中…', clipped, '正在请求译文…');

    try {
      const result: TranslationResult = await TranslationService.translateAuto(clipped);
      if (!result.ok || result.text.length === 0) {
        PlatformService.getInstance().updateFloatingContent(
          '翻译失败',
          clipped,
          result.error.length > 0 ? result.error : '请检查网络后重试'
        );
        return;
      }
      const header: string = result.from.indexOf('zh') === 0
        ? '中 → 英 · 悬浮翻译'
        : '英 → 中 · 悬浮翻译';
      this.lastTranslated = result.text;
      PlatformService.getInstance().updateFloatingContent(header, clipped, result.text);
      await HistoryStore.getInstance().add(
        HistoryItem.create(clipped, result.text, result.from, result.to, result.online)
      );
    } catch (err) {
      PlatformService.getInstance().updateFloatingContent('翻译失败', clipped, '网络异常，请稍后重试');
    } finally {
      this.translating = false;
    }
  }

  private async copyTranslation(): Promise<void> {
    if (this.lastTranslated.length === 0) {
      return;
    }
    const ok: boolean = await PlatformService.getInstance().copyToClipboard(this.lastTranslated);
    if (ok) {
      PlatformService.getInstance().updateFloatingContent('已复制译文 ✓', this.floatSource, this.floatBody);
    }
  }

  private async toggleCollapse(): Promise<void> {
    this.collapsed = !this.collapsed;
    await PlatformService.getInstance().setFloatingCollapsed(this.collapsed);
  }

  private async closeWindow(): Promise<void> {
    await PlatformService.getInstance().stopFloatingWindow();
  }

  build() {
    if (this.collapsed) {
      Column() {
        Text('译')
          .fontSize(17)
          .fontWeight(FontWeight.Bold)
          .fontColor(Color.White)
          .textAlign(TextAlign.Center)
          .width(48)
          .height(48)
          .borderRadius(24)
          .backgroundColor(this.tokens.primary)
          .onClick(() => {
            void this.toggleCollapse();
          })
      }
      .width('100%')
      .height('100%')
      .justifyContent(FlexAlign.Center)
      .alignItems(HorizontalAlign.Center)
      .gesture(
        PanGesture()
          .onActionStart((event: GestureEvent) => {
            this.lastDragX = event.offsetX;
            this.lastDragY = event.offsetY;
          })
          .onActionUpdate((event: GestureEvent) => {
            const dx: number = (event.offsetX - this.lastDragX) * 2.5;
            const dy: number = (event.offsetY - this.lastDragY) * 2.5;
            this.lastDragX = event.offsetX;
            this.lastDragY = event.offsetY;
            void PlatformService.getInstance().moveFloatingWindowBy(dx, dy);
          })
      )
    } else {
      Column({ space: 6 }) {
        // 顶部拖拽栏
        Row() {
          Text(this.floatTitle)
            .fontSize(13)
            .fontWeight(FontWeight.Medium)
            .fontColor(this.tokens.primary)
            .maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
            .layoutWeight(1)
          Text('—')
            .fontSize(14)
            .fontColor(this.tokens.label2)
            .padding({ left: 10, right: 10, top: 2, bottom: 2 })
            .onClick(() => {
              void this.toggleCollapse();
            })
          Text('×')
            .fontSize(18)
            .fontColor(this.tokens.label2)
            .padding({ left: 6, right: 2 })
            .onClick(() => {
              void this.closeWindow();
            })
        }
        .width('100%')
        .gesture(
          PanGesture()
            .onActionStart((event: GestureEvent) => {
              this.lastDragX = event.offsetX;
              this.lastDragY = event.offsetY;
            })
            .onActionUpdate((event: GestureEvent) => {
              const dx: number = (event.offsetX - this.lastDragX) * 2.5;
              const dy: number = (event.offsetY - this.lastDragY) * 2.5;
              this.lastDragX = event.offsetX;
              this.lastDragY = event.offsetY;
              void PlatformService.getInstance().moveFloatingWindowBy(dx, dy);
            })
        )

        // 原文摘要
        Text(this.floatSource.replace(/\n/g, ' '))
          .fontSize(12)
          .fontColor(this.tokens.label2)
          .maxLines(2)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .width('100%')

        // 完整多行可滚动译文区（零截断）
        Scroll() {
          Text(this.floatBody)
            .fontSize(15)
            .fontWeight(FontWeight.Medium)
            .fontColor(this.tokens.label)
            .lineHeight(22)
            .width('100%')
        }
        .width('100%')
        .layoutWeight(1)
        .scrollBar(BarState.Auto)

        // 底部快捷操作栏
        Row({ space: 8 }) {
          Text(this.translating ? '翻译中…' : '▶ 翻译剪贴板')
            .fontSize(13)
            .fontWeight(FontWeight.Medium)
            .fontColor(Color.White)
            .textAlign(TextAlign.Center)
            .padding({ left: 12, right: 12, top: 7, bottom: 7 })
            .borderRadius(8)
            .backgroundColor(this.tokens.primary)
            .layoutWeight(1)
            .onClick(() => {
              void this.translateClipboard();
            })

          if (this.lastTranslated.length > 0) {
            Text('复制译文')
              .fontSize(13)
              .fontColor(this.tokens.label)
              .textAlign(TextAlign.Center)
              .padding({ left: 12, right: 12, top: 7, bottom: 7 })
              .borderRadius(8)
              .backgroundColor(this.tokens.surface2)
              .onClick(() => {
                void this.copyTranslation();
              })
          }
        }
        .width('100%')
      }
      .width('100%')
      .height('100%')
      .padding(12)
      .borderRadius(16)
      .backgroundColor(this.tokens.surface)
      .border({ width: 1, color: this.tokens.sep })
    }
  }
}
