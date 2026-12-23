package com.simplifiedlogic.nitro.jshell;
import com.sun.net.httpserver.*;
import java.net.*;
public class Local {
 public static void main(String[] a)throws Exception{
 var s=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
 s.createContext("/"+System.getenv("LOCAL_KEY"),new JshellHttpHandler());
 s.start();
 System.out.println("PORT="+s.getAddress().getPort());
 System.in.read();
 System.exit(0);
 }
}
