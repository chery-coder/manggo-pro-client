import { Theme } from '../common/Theme';
import { Messages } from '../common/Constants';
import { OcrResult, OcrPickResult, TranslationResult } from '../common/Result';
import { HistoryItem } from '../common/Models';
import { HistoryStore } from '../services/HistoryStore';
import { TranslationService } from '../services/TranslationService';
import { PlatformService } from '../platform/PlatformService';
import { OcrService } from '../platform/OcrService';
import { StoreContext } from '../platform/PreferencesService';

@Component
export struct OcrPage {
  @StorageLink('manggo_ocr_status') ocrStatus: string = 'idle';
  @StorageLink('manggo_src_lang') srcLang: string = 'zh';
  @StorageLink('manggo_dst_lang') dstLang: string = 'en';
  @StorageLink('manggo_input') inputText: string = '';
  @State recognized: string = '';
  @State translated: string = '';
  @State offlineNote: string = '';
  @State error: string = '';
  @State busy: boolean = false;
  @State tip: string = '点击快门选择图片';

  private showResult(): boolean {
    return this.recognized.length > 0 || this.translated.length > 0 ||
      this.error.length > 0 || this.offlineNote.length > 0;
  }

  private async pickAndRecognize(): Promise<void> {
    if (this.busy) {
      return;
    }
    this.busy = true;
    this.error = '';
    this.recognized = '';
    this.translated = '';
    this.offlineNote = '';
    this.ocrStatus = 'loading';
    this.tip = '正在识别…';
    if (!OcrService.isAvailable()) {
      this.error = Messages.OCR_UNSUPPORTED;
      this.ocrStatus = 'error';
      this.tip = '当前设备不支持文字识别';
      this.busy = false;
      return;
    }
    try {
      const ctx: StoreContext = getContext(this) as StoreContext;
      const picked: OcrPickResult = await OcrService.pickImage(ctx);
      if (!picked.ok) {
        this.error = picked.error;
        this.ocrStatus = 'error';
        this.tip = '识别未完成，请重试';
        return;
      }
      const result: OcrResult = await OcrService.recognize(picked.uri);
      if (!result.ok) {
        this.error = result.error;
        this.ocrStatus = 'error';
        this.tip = '识别未完成，请重试';
        return;
      }
      this.recognized = result.text;
      AppStorage.setOrCreate('manggo_input', result.text);
      this.ocrStatus = 'success';
      this.tip = '识别完成 · 可复制或翻译';
    } catch (err) {
      this.error = Messages.OCR_UNSUPPORTED;
      this.ocrStatus = 'error';
      this.tip = '识别失败，请重试';
    } finally {
      this.busy = false;
      await OcrService.release();
    }
  }

  private async copyRecognized(): Promise<void> {
    if (this.recognized.length === 0) {
      return;
    }
    const ok: boolean = await PlatformService.getInstance().copyToClipboard(this.recognized);
    if (!ok) {
      this.error = Messages.COPY_FAILED;
    }
  }

  private async translateRecognized(): Promise<void> {
    if (this.recognized.length === 0) {
      return;
    }
    this.error = '';
    this.offlineNote = '';
    const r: TranslationResult = await TranslationService.translate(
      this.recognized, this.srcLang, this.dstLang);
    if (!r.ok) {
      this.error = r.error;
      this.translated = '';
      return;
    }
    this.translated = r.text;
    if (r.online === false) {
      this.offlineNote = Messages.OFFLINE_HIT;
    }
    await HistoryStore.getInstance().add(
      HistoryItem.create(this.recognized, r.text, r.from, r.to, r.online));
  }

  build() {
    Stack() {
      Column()
        .width('100%')
        .height('100%')
        .backgroundColor('#0E140D')

      Text('拍照取词 / 从相册选图')
        .fontSize(14)
        .fontColor('#B3FFFFFF')
        .align(Alignment.Top)
        .margin({ top: 28 })

      Stack() {
        Text(this.tip)
          .fontSize(14)
          .fontColor('#B3FFFFFF')
          .textAlign(TextAlign.Center)
          .padding({ left: 18, right: 18 })
      }
      .width(260)
      .height(260)
      .borderRadius(16)
      .border({ width: 2, color: '#8CFFFFFF' })
      .margin({ bottom: 150 })

      Column({ space: 10 }) {
        if (this.showResult()) {
          Column({ space: 6 }) {
            if (this.recognized.length > 0) {
              Text('识别：' + this.recognized)
                .fontSize(13)
                .fontColor(Theme.label)
                .maxLines(3)
                .textOverflow({ overflow: TextOverflow.Ellipsis })
                .width('100%')
            }
            if (this.translated.length > 0) {
              Text('译文：' + this.translated)
                .fontSize(13)
                .fontColor(Theme.primaryDeep)
                .maxLines(3)
                .textOverflow({ overflow: TextOverflow.Ellipsis })
                .width('100%')
            }
            if (this.offlineNote.length > 0) {
              Text(this.offlineNote)
                .fontSize(11)
                .fontColor(Theme.label2)
                .width('100%')
            }
            if (this.error.length > 0) {
              Text(this.error)
                .fontSize(12)
                .fontColor(Theme.danger)
                .width('100%')
            }
          }
          .alignItems(HorizontalAlign.Start)
          .width('100%')
          .padding(12)
          .backgroundColor(Theme.surface)
          .borderRadius(Theme.radiusMd)
        }

        Row({ space: 10 }) {
          Text('复制识别结果')
            .fontSize(13)
            .fontColor(Theme.surface)
            .textAlign(TextAlign.Center)
            .padding({ left: 14, right: 14, top: 10, bottom: 10 })
            .backgroundColor(Theme.primary)
            .borderRadius(Theme.radiusSm)
            .layoutWeight(1)
            .onClick(() => {
              this.copyRecognized();
            })
          Text('翻译识别结果')
            .fontSize(13)
            .fontColor(Theme.surface)
            .textAlign(TextAlign.Center)
            .padding({ left: 14, right: 14, top: 10, bottom: 10 })
            .backgroundColor(Theme.primaryDeep)
            .borderRadius(Theme.radiusSm)
            .layoutWeight(1)
            .onClick(() => {
              this.translateRecognized();
            })
        }
        .width('100%')

        Button() {
          Text('◉')
            .fontSize(28)
            .fontColor(Theme.primaryDeep)
        }
        .width(64)
        .height(64)
        .borderRadius(32)
        .backgroundColor(Theme.surface)
        .border({ width: 4, color: Theme.accent })
        .onClick(() => {
          this.pickAndRecognize();
        })
      }
      .width('86%')
      .align(Alignment.Bottom)
      .margin({ bottom: 24 })
    }
    .width('100%')
    .height('100%')
    .backgroundColor('#0E140D')
  }
}
