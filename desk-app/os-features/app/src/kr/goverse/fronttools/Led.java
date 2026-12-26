package kr.goverse.fronttools;

import android.content.Context;
import android.content.SharedPreferences;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

/** 불빛 설정. files/led/conf 를 쓰면 OS 안의 도우미가 읽어 실제 불빛을 바꾼다. */
final class Led {
    static final String[] COLORS = {"초록", "빨강", "노랑"};
    private final Context context;
    final SharedPreferences pref;

    Led(Context c) { context = c.getApplicationContext() == null ? c : c.getApplicationContext(); pref = context.getSharedPreferences("led", 0); }

    boolean on() { return pref.getBoolean("on", false); }
    int color() { return pref.getInt("color", 0); }
    int bright() { return pref.getInt("bright", 12); }
    boolean blink() { return pref.getBoolean("blink", false); }
    boolean night() { return pref.getBoolean("night", true); }
    int from() { return pref.getInt("from", 23 * 60); }
    int to() { return pref.getInt("to", 7 * 60); }
    boolean apps() { return pref.getBoolean("apps", true); }

    void set(String key, boolean v) { pref.edit().putBoolean(key, v).commit(); save(); }
    void set(String key, int v) { pref.edit().putInt(key, v).commit(); save(); }

    /** 모양을 고르면 바로 보이도록 불빛도 켠다. */
    void look(String key, Object v) {
        SharedPreferences.Editor e = pref.edit().putBoolean("on", true);
        if (v instanceof Boolean) e.putBoolean(key, (Boolean) v); else e.putInt(key, (Integer) v);
        e.commit(); save();
    }

    String brightName() { return bright() < 30 ? "은은하게" : bright() < 70 ? "보통" : "밝게"; }
    String summary() { return on() ? COLORS[color()] + ", " + brightName() : "꺼짐"; }
    private static int stamp(int minutes) { return 10000 + minutes / 60 * 100 + minutes % 60; }

    /** 도우미가 읽는 글. 숫자만 쓴다. */
    String conf() {
        int v = Math.max(3, Math.round(bright() * 1.7f));
        int red = color() == 0 ? 0 : v, green = color() == 1 ? 0 : v;
        if (color() == 2) { red = Math.min(170, v + 20); green = Math.round(red * 0.35f); }   // 초록이 더 밝게 보여 줄여야 노랑이 된다
        return "on=" + (on() ? 1 : 0) + "\nred=" + red + "\ngreen=" + green
            + "\nblink=" + (blink() ? 1 : 0) + "\nnight=" + (night() ? 1 : 0) + "\nfrom=" + stamp(from()) + "\nto=" + stamp(to())
            + "\napps=" + (apps() ? 1 : 0) + "\n";
    }

    private synchronized void save() {
        File dir = new File(context.getFilesDir(), "led");
        if (!dir.isDirectory() && !dir.mkdirs()) return;
        try (FileOutputStream out = new FileOutputStream(new File(dir, "conf"))) {
            out.write(conf().getBytes(StandardCharsets.US_ASCII));
        } catch (IOException ignored) { }
        context.getContentResolver().notifyChange(SummaryProvider.URI, null);
    }
}
