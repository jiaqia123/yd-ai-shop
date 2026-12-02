/* antd 主题：主色、背景、圆角都对齐原生版的 :root 变量，
   这样从 HTML 版切过来视觉上是"同一套设计换了组件库"，而不是换了个系统。 */
const theme = {
  token: {
    colorPrimary: "#ff6b35",
    colorInfo: "#ff6b35",
    colorLink: "#ff6b35",
    colorSuccess: "#00b42a",
    colorError: "#f53f3f",
    colorWarning: "#ff7d00",
    colorTextBase: "#1f2329",
    colorBgLayout: "#f6f7f9",
    borderRadius: 6,
    fontSize: 14,
    // 紧凑：原生版控件高度 34px、表格行内边距 8px，这里贴着它的密度走
    controlHeight: 34,
    wireframe: false,
  },
  components: {
    Layout: {
      headerBg: "#ffffff",
      headerHeight: 56,
      headerPadding: "0 16px",
      bodyBg: "#f6f7f9",
    },
    Menu: {
      itemHeight: 34,
      horizontalItemSelectedColor: "#ff6b35",
      activeBarHeight: 2,
      itemMarginInline: 2,
    },
    Table: {
      headerBg: "#fafbfc",
      headerColor: "#646a73",
      cellPaddingBlock: 9,
      cellPaddingInline: 12,
      borderColor: "#e5e6eb",
    },
    Card: {
      headerFontSize: 14,
      paddingLG: 16,
    },
    Form: {
      itemMarginBottom: 16,
      verticalLabelPadding: "0 0 4px",
    },
    Descriptions: {
      labelBg: "#fafbfc",
    },
  },
};

export default theme;
