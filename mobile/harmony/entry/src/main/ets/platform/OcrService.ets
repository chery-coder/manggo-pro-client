/**
 * 拍照取词 / 相册选图 + 文字识别适配层。
 *
 * ⚠️ 需 DevEco 首编译校验的 Kit 名集中在下面「这一处」import 块里（见 BUILD.md U11）：
 *   @kit.MediaLibraryKit → photoAccessHelper.PhotoViewPicker
 *   @kit.CoreFileKit     → fileIo.open / fileIo.close
 *   @kit.ImageKit        → image.createImageSource / createPixelMap
 *   @kit.CoreVisionKit   → textRecognition.init / recognizeText / release
 * syscap 字符串集中在 SYSCAP_* 常量块（见 U12）。
 *
 * 能力不支持、选图失败、无文本时只返回带可读文案的失败结果，
 * 绝不回填任何假识别结果；所有异常都在本层消化，不抛到 UI。
 */
import { photoAccessHelper } from '@kit.MediaLibraryKit';
import { fileIo } from '@kit.CoreFileKit';
import { image } from '@kit.ImageKit';
import { textRecognition } from '@kit.CoreVisionKit';
import { StoreContext } from './PreferencesService';
import { Messages } from '../common/Constants';
import { OcrResult, OcrPickResult } from '../common/Result';

export class OcrService {
  /** ⚠️ 需 DevEco 校验：syscap 字符串与目标 SDK 是否一致。 */
  private static readonly SYSCAP_VISION: string = 'SystemCapability.AI.Component.TextRecognition';
  private static readonly SYSCAP_IMAGE: string = 'SystemCapability.Multimedia.Image.Core';
  private static readonly SYSCAP_PHOTO: string = 'SystemCapability.FileManagement.PhotoAccessHelper.Core';
  private static readonly SYSCAP_FILEIO: string = 'SystemCapability.FileManagement.File.FileIO';

  private static imageSource: image.ImageSource | undefined = undefined;
  private static pixelMap: image.PixelMap | undefined = undefined;
  private static openedFile: fileIo.File | undefined = undefined;

  /**
   * 能力探测：canIUse + 结构探测 + try/catch。
   * syscap 字符串若与本机 SDK 不匹配，以结构探测为准，避免把可用能力误判为「不支持」。
   */
  static isAvailable(): boolean {
    let declared: boolean = false;
    try {
      declared = canIUse(OcrService.SYSCAP_VISION) &&
        canIUse(OcrService.SYSCAP_IMAGE) &&
        canIUse(OcrService.SYSCAP_PHOTO) &&
        canIUse(OcrService.SYSCAP_FILEIO);
    } catch (err) {
      declared = false;
    }
    let structural: boolean = false;
    try {
      structural = typeof textRecognition.recognizeText === 'function' &&
        typeof image.createImageSource === 'function' &&
        typeof fileIo.open === 'function' &&
        typeof photoAccessHelper.PhotoViewPicker === 'function';
    } catch (err) {
      structural = false;
    }
    return declared || structural;
  }

  /**
   * 选图流水线：PhotoViewPicker → uri → fileIo.open → image.createImageSource →
   * createPixelMap（提前验证图片可解码）→ 释放 → 返回 uri。
   * common/Result.ets 不得引入 Kit 类型，故 OcrPickResult 只携带 uri，
   * 真正的 PixelMap 在 recognize(uri) 里按 uri 重建。
   */
  static async pickImage(context: StoreContext): Promise<OcrPickResult> {
    if (!OcrService.isAvailable()) {
      return OcrPickResult.fail(Messages.OCR_UNSUPPORTED, true);
    }
    if (context === undefined || context === null) {
      return OcrPickResult.fail(Messages.OCR_UNSUPPORTED, true);
    }
    try {
      const options = new photoAccessHelper.PhotoSelectOptions();
      options.MIMEType = photoAccessHelper.PhotoViewMIMETypes.IMAGE_TYPE;
      options.maxSelectNumber = 1;
      const picker = new photoAccessHelper.PhotoViewPicker();
      const picked = await picker.select(options);
      if (picked.photoUris.length === 0) {
        return OcrPickResult.fail(Messages.OCR_PICK_CANCELLED);
      }
      const uri: string = picked.photoUris[0];
      const decoded: boolean = await OcrService.decode(uri);
      await OcrService.release();
      if (!decoded) {
        return OcrPickResult.fail(Messages.OCR_PICK_FAILED);
      }
      return OcrPickResult.success(uri);
    } catch (err) {
      await OcrService.release();
      return OcrPickResult.fail(Messages.OCR_UNSUPPORTED, true);
    }
  }

  /** 按 uri 打开并解码图片，失败时自动释放已申请的资源。 */
  private static async decode(uri: string): Promise<boolean> {
    try {
      const file: fileIo.File = await fileIo.open(uri, fileIo.OpenMode.READ_ONLY);
      OcrService.openedFile = file;
      const source: image.ImageSource = image.createImageSource(file.fd);
      OcrService.imageSource = source;
      const map: image.PixelMap = await source.createPixelMap();
      OcrService.pixelMap = map;
      return true;
    } catch (err) {
      await OcrService.release();
      return false;
    }
  }

  /** 识别文字；无文本返回 Messages.OCR_EMPTY，不回填任何假内容。 */
  static async recognize(uri: string): Promise<OcrResult> {
    if (!OcrService.isAvailable()) {
      return OcrResult.fail(Messages.OCR_UNSUPPORTED, true);
    }
    if (uri.trim().length === 0) {
      return OcrResult.fail(Messages.OCR_PICK_FAILED);
    }
    const decoded: boolean = await OcrService.decode(uri);
    if (!decoded) {
      return OcrResult.fail(Messages.OCR_PICK_FAILED);
    }
    const map: image.PixelMap | undefined = OcrService.pixelMap;
    if (map === undefined) {
      await OcrService.release();
      return OcrResult.fail(Messages.OCR_PICK_FAILED);
    }
    try {
      await textRecognition.init();
      const info: textRecognition.VisionInfo = { pixelMap: map };
      const recognized: textRecognition.TextRecognitionResult =
        await textRecognition.recognizeText(info);
      const text: string = recognized.value.trim();
      if (text.length === 0) {
        return OcrResult.fail(Messages.OCR_EMPTY);
      }
      return OcrResult.success(text);
    } catch (err) {
      return OcrResult.fail(Messages.OCR_UNSUPPORTED, true);
    } finally {
      await OcrService.release();
    }
  }

  /** 释放 PixelMap / ImageSource / 文件句柄 / 识别引擎，任何一步失败都不抛异常。 */
  static async release(): Promise<void> {
    const map: image.PixelMap | undefined = OcrService.pixelMap;
    if (map !== undefined) {
      try {
        map.release();
      } catch (err) {
        // 释放失败不影响结果返回
      }
      OcrService.pixelMap = undefined;
    }
    const source: image.ImageSource | undefined = OcrService.imageSource;
    if (source !== undefined) {
      try {
        source.release();
      } catch (err) {
        // 释放失败不影响结果返回
      }
      OcrService.imageSource = undefined;
    }
    const file: fileIo.File | undefined = OcrService.openedFile;
    if (file !== undefined) {
      try {
        await fileIo.close(file);
      } catch (err) {
        // 释放失败不影响结果返回
      }
      OcrService.openedFile = undefined;
    }
    try {
      await textRecognition.release();
    } catch (err) {
      // 引擎未初始化或已释放时会走到这里，忽略即可
    }
  }
}
