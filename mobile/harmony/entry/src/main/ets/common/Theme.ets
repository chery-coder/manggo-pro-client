/**
 * 主题色板。保留原有 Theme 类名与全部静态字段，页面可直接继续引用。
 * 新增 ThemeTokens 契约与 of()/light()/dark() 便于后续深色模式切换。
 */

/** 一套完整的颜色 / 圆角令牌。 */
export interface ThemeTokens {
  primary: string;
  primaryPress: string;
  primaryDeep: string;
  primarySoft: string;
  accent: string;
  label: string;
  label2: string;
  label3: string;
  bg: string;
  surface: string;
  surface2: string;
  surface3: string;
  sep: string;
  danger: string;
  radiusLg: number;
  radiusMd: number;
  radiusSm: number;
}

export class Theme {
  static readonly primary: string = '#2ECC71';
  static readonly primaryPress: string = '#27AE60';
  static readonly primaryDeep: string = '#1E8449';
  static readonly primarySoft: string = '#EAFBF0';
  static readonly accent: string = '#EA580C';
  static readonly label: string = '#10131A';
  static readonly label2: string = '#5B626B';
  static readonly label3: string = '#8A9099';
  static readonly bg: string = '#FFFFFF';
  static readonly surface: string = '#FFFFFF';
  static readonly surface2: string = '#F4F6F7';
  /** 浅色下第三级表面沿用 surface2 的值（原设计未定义浅色 surface3） */
  static readonly surface3: string = '#F4F6F7';
  static readonly sep: string = '#14000000';
  static readonly danger: string = '#E5484D';
  static readonly radiusLg: number = 24;
  static readonly radiusMd: number = 18;
  static readonly radiusSm: number = 13;

  /** 浅色令牌，逐字沿用现状值。 */
  static light(): ThemeTokens {
    const tokens: ThemeTokens = {
      primary: Theme.primary,
      primaryPress: Theme.primaryPress,
      primaryDeep: Theme.primaryDeep,
      primarySoft: Theme.primarySoft,
      accent: Theme.accent,
      label: Theme.label,
      label2: Theme.label2,
      label3: Theme.label3,
      bg: Theme.bg,
      surface: Theme.surface,
      surface2: Theme.surface2,
      surface3: Theme.surface3,
      sep: Theme.sep,
      danger: Theme.danger,
      radiusLg: Theme.radiusLg,
      radiusMd: Theme.radiusMd,
      radiusSm: Theme.radiusSm
    };
    return tokens;
  }

  /** 深色令牌：主色 / 辅色保持不变，只调整背景与文字层级。 */
  static dark(): ThemeTokens {
    const tokens: ThemeTokens = {
      primary: '#2ECC71',
      primaryPress: '#27AE60',
      primaryDeep: '#1E8449',
      primarySoft: '#103A28',
      accent: '#EA580C',
      label: '#EDEFF1',
      label2: '#A8AEB5',
      label3: '#7C838C',
      bg: '#0B0C0E',
      surface: '#1C1E22',
      surface2: '#262A2F',
      surface3: '#33383E',
      sep: '#1AFFFFFF',
      danger: '#E5484D',
      radiusLg: 24,
      radiusMd: 18,
      radiusSm: 13
    };
    return tokens;
  }

  static of(dark: boolean): ThemeTokens {
    return dark ? Theme.dark() : Theme.light();
  }
}
