/* antd 主题：只影响交互组件（输入框、按钮、分页、弹窗）。
   商城的视觉主体由 styles/global.css + 各页 css 决定，这里把主色换成品牌红，
   免得输入框聚焦时出现一条橙色描边。 */
const theme = {
  token: {
    colorPrimary: "#d9352f",
    colorInfo: "#d9352f",
    colorLink: "#d9352f",
    colorSuccess: "#52c41a",
    colorError: "#d9352f",
    colorWarning: "#fa8c16",
    colorTextBase: "#333",
    colorBgLayout: "#f5f5f5",
    borderRadius: 4,
    fontSize: 14,
    controlHeight: 36,
    wireframe: false,
  },
  components: {
    Button: {
      // 商城按钮比后台更方正，和效果图的直角红块一致
      borderRadius: 2,
    },
    Input: {
      paddingBlock: 6,
    },
    Pagination: {
      itemActiveBg: "#d9352f",
    },
  },
};

export default theme;
