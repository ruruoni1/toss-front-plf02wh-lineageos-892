package kr.goverse.fronttools;

import android.app.TimePickerDialog;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;

public final class LedActivity extends Page {
    private Switch power;

    @Override void build() {
        Led led = new Led(this);
        LinearLayout main = column(20); main.setBackground(round(head, 26));
        power = toggle(main, "옆면 불빛 사용", null, led.on(), v -> led.set("on", v));
        root.addView(main); space(root, 12);

        LinearLayout look = group();
        choices(item(look), "색", Led.COLORS, new int[]{0xFF1FD15B, 0xFFFF3B30, 0xFFFFD23C}, led.color(), i -> { led.look("color", i); power.setChecked(true); });
        TextView[] name = new TextView[1];
        name[0] = slider(item(look), "밝기", led.brightName(), 1, 100, led.bright(), v -> { led.look("bright", v); power.setChecked(true); name[0].setText(led.brightName()); }, null);
        choices(item(look), "켜지는 모양", new String[]{"계속 켜기", "천천히 깜빡이기"}, null, led.blink() ? 1 : 0, i -> { led.look("blink", i == 1); power.setChecked(true); });

        LinearLayout more = group(), night = item(more);
        toggle(night, "밤에는 끄기", null, led.night(), v -> led.set("night", v));
        LinearLayout times = row(); time(times, led, "from", "끄는 시각"); time(times, led, "to", "켜는 시각"); space(night, 6); night.addView(times);
        toggle(item(more), "앱이 불빛을 바꾸도록 허용", "책상 비서 같은 앱이 알림 색을 켤 수 있어요", led.apps(), v -> led.set("apps", v));
        tileButton(LedTile.class, getString(R.string.led), R.drawable.ic_led);
    }
    @Override protected void onResume() { super.onResume(); power.setChecked(new Led(this).on()); }

    private void time(LinearLayout parent, Led led, String key, String title) {
        TextView t = label("", 14, text); t.setGravity(android.view.Gravity.CENTER); t.setBackground(press(chip, 14));
        Runnable show = () -> { int m = key.equals("from") ? led.from() : led.to(), h = m / 60; t.setText(title + "  " + (h < 12 ? "오전 " : "오후 ") + (h % 12 == 0 ? 12 : h % 12) + String.format(":%02d", m % 60)); };
        show.run();
        t.setOnClickListener(v -> { int m = key.equals("from") ? led.from() : led.to(); new TimePickerDialog(this, (p, h, n) -> { led.set(key, h * 60 + n); show.run(); }, m / 60, m % 60, false).show(); });
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, dp(46), 1); if (parent.getChildCount() > 0) p.setMarginStart(dp(8)); parent.addView(t, p);
    }
}
