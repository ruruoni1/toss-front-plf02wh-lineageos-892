package kr.goverse.fronttools;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;

/** 설정 첫 화면의 "옆면 불빛" 아래에 지금 상태를 보여 준다. */
public final class SummaryProvider extends ContentProvider {
    static final Uri URI = Uri.parse("content://kr.goverse.fronttools.summary/led");
    @Override public boolean onCreate() { return true; }
    @Override public Bundle call(String method, String arg, Bundle extras) {
        Bundle b = new Bundle();
        Led led = new Led(getContext());
        b.putString("com.android.settings.summary", led.summary());
        b.putBoolean("on", led.on()); b.putBoolean("apps", led.apps());
        return b;
    }
    @Override public Cursor query(Uri u, String[] p, String s, String[] a, String o) { return null; }
    @Override public String getType(Uri u) { return null; }
    @Override public Uri insert(Uri u, ContentValues v) { return null; }
    @Override public int delete(Uri u, String s, String[] a) { return 0; }
    @Override public int update(Uri u, ContentValues v, String s, String[] a) { return 0; }
}
