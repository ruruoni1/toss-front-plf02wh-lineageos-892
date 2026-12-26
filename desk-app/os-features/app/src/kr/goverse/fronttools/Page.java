package kr.goverse.fronttools;

import android.app.Activity;
import android.app.StatusBarManager;
import android.content.ComponentName;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.Insets;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.Icon;
import android.graphics.drawable.RippleDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;
import java.util.function.Consumer;
import java.util.function.IntConsumer;

/** 두 화면이 함께 쓰는 설정 화면 모양. 색은 단말기 테마를 따른다. */
abstract class Page extends Activity {
    int bg, card, text, sub, accent, onAccent, chip, head;
    LinearLayout root;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        boolean dark = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        bg = getColor(dark ? android.R.color.system_neutral1_900 : android.R.color.system_neutral1_50);
        card = getColor(dark ? android.R.color.system_neutral1_800 : android.R.color.system_neutral1_0);
        text = getColor(dark ? android.R.color.system_neutral1_50 : android.R.color.system_neutral1_900);
        sub = getColor(dark ? android.R.color.system_neutral2_200 : android.R.color.system_neutral2_700);
        accent = getColor(dark ? android.R.color.system_accent1_200 : android.R.color.system_accent1_600);
        onAccent = getColor(dark ? android.R.color.system_accent1_800 : android.R.color.system_accent1_0);
        chip = getColor(dark ? android.R.color.system_neutral2_700 : android.R.color.system_neutral2_100);
        head = getColor(dark ? android.R.color.system_accent1_700 : android.R.color.system_accent1_100);
        if (getActionBar() != null) getActionBar().hide();
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(bg);
        root = column(0);
        root.setPadding(dp(18), 0, dp(18), dp(24));
        scroll.addView(root);
        scroll.setOnApplyWindowInsetsListener((v, in) -> {
            Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            v.setPadding(i.left, i.top, i.right, i.bottom);
            return in;
        });
        setContentView(scroll);
        int light = dark ? 0 : WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
        getWindow().getInsetsController().setSystemBarsAppearance(light, WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
        LinearLayout top = row();
        TextView back = label("‹", 30, text);
        back.setGravity(Gravity.CENTER); back.setContentDescription("뒤로"); back.setBackground(press(0, 24)); back.setOnClickListener(v -> finish());
        top.addView(back, new LinearLayout.LayoutParams(dp(48), dp(48)));
        top.addView(label(getTitle().toString(), 24, text));
        space(root, 6); root.addView(top); space(root, 8);
        build();
    }
    abstract void build();

    int dp(float v) { return Math.round(v * getResources().getDisplayMetrics().density); }
    TextView label(String s, int size, int color) { TextView t = new TextView(this); t.setText(s); t.setTextSize(size); t.setTextColor(color); return t; }
    LinearLayout column(int pad) { LinearLayout l = new LinearLayout(this); l.setOrientation(LinearLayout.VERTICAL); l.setPadding(dp(pad), dp(pad * .75f), dp(pad), dp(pad * .75f)); return l; }
    LinearLayout row() { LinearLayout l = new LinearLayout(this); l.setGravity(Gravity.CENTER_VERTICAL); return l; }
    void space(LinearLayout l, int h) { l.addView(new View(this), new LinearLayout.LayoutParams(1, dp(h))); }
    GradientDrawable round(int color, int r) { GradientDrawable g = new GradientDrawable(); g.setColor(color); g.setCornerRadius(dp(r)); return g; }
    RippleDrawable press(int color, int r) { return new RippleDrawable(ColorStateList.valueOf(sub & 0x33FFFFFF), round(color, r), round(-1, r)); }

    /** 흰 카드 하나. */
    LinearLayout group() { LinearLayout g = column(0); g.setBackground(round(card, 20)); g.setClipToOutline(true); root.addView(g); space(root, 12); return g; }
    LinearLayout item(LinearLayout group) {
        if (group.getChildCount() > 0) { View line = new View(this); line.setBackgroundColor(bg); group.addView(line, new LinearLayout.LayoutParams(-1, dp(2))); }
        LinearLayout c = column(18); group.addView(c); return c;
    }
    Switch toggle(LinearLayout parent, String title, String note, boolean on, Consumer<Boolean> change) {
        LinearLayout r = row(), t = column(0); r.setMinimumHeight(dp(40));
        t.addView(label(title, 16, text));
        if (note != null) t.addView(label(note, 13, sub));
        r.addView(t, new LinearLayout.LayoutParams(0, -2, 1));
        Switch s = new Switch(this); s.setChecked(on); s.setContentDescription(title);
        s.setOnCheckedChangeListener((b, v) -> change.accept(v)); r.addView(s); r.setOnClickListener(v -> s.toggle());
        parent.addView(r); return s;
    }
    /** 이름과 현재 값, 그 아래 막대. 값 글자를 돌려준다. */
    TextView slider(LinearLayout parent, String title, String value, int min, int max, int now, IntConsumer move, Runnable done) {
        LinearLayout r = row(); r.addView(label(title, 15, text), new LinearLayout.LayoutParams(0, -2, 1));
        TextView v = label(value, 14, sub); r.addView(v); parent.addView(r); space(parent, 6);
        SeekBar bar = new SeekBar(this); bar.setMin(min); bar.setMax(max); bar.setProgress(now); bar.setContentDescription(title);
        bar.setProgressTintList(ColorStateList.valueOf(accent)); bar.setThumbTintList(ColorStateList.valueOf(accent));
        bar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar b, int p, boolean user) { if (user) move.accept(p); }
            @Override public void onStartTrackingTouch(SeekBar b) { }
            @Override public void onStopTrackingTouch(SeekBar b) { if (done != null) done.run(); }
        });
        parent.addView(bar, new LinearLayout.LayoutParams(-1, dp(40))); return v;
    }
    void choices(LinearLayout parent, String title, String[] names, int[] dots, int now, IntConsumer pick) {
        parent.addView(label(title, 15, text)); space(parent, 10);
        LinearLayout r = row(); TextView[] all = new TextView[names.length];
        for (int i = 0; i < names.length; i++) {
            int k = i; TextView t = all[i] = label(names[i], 14, text); t.setGravity(Gravity.CENTER);
            t.setOnClickListener(v -> { mark(all, k); pick.accept(k); });
            if (dots != null) { GradientDrawable d = round(dots[i], 7); d.setSize(dp(14), dp(14)); d.setBounds(0, 0, dp(14), dp(14)); t.setCompoundDrawablesRelative(d, null, null, null); t.setCompoundDrawablePadding(dp(8)); t.setPadding(dp(26), 0, dp(26), 0); }
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, dp(48), 1); if (i > 0) p.setMarginStart(dp(8)); r.addView(t, p);
        }
        mark(all, now); parent.addView(r);
    }
    private void mark(TextView[] all, int k) {
        for (int i = 0; i < all.length; i++) { all[i].setBackground(press(i == k ? accent : chip, 14)); all[i].setTextColor(i == k ? onAccent : text); all[i].setSelected(i == k); }
    }
    /** 빠른 설정에 버튼을 넣어 달라고 묻는 안드로이드 창을 띄운다. */
    void tileButton(Class<?> tile, String name, int icon) {
        TextView t = label("빠른 설정에 버튼 추가", 15, accent); t.setGravity(Gravity.CENTER); t.setBackground(press(card, 20));
        t.setOnClickListener(v -> getSystemService(StatusBarManager.class).requestAddTileService(new ComponentName(this, tile), name, Icon.createWithResource(this, icon), getMainExecutor(), r -> { }));
        root.addView(t, new LinearLayout.LayoutParams(-1, dp(52)));
    }
}
